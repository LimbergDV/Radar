"""Buscador en vivo contra las APIs publicas de cada fuente.

A diferencia del sync programado, esto **no escribe en la base**: es la
herramienta "buscador" que un agente usa para explorar un tema ahora mismo.
Por eso tampoco aplica las keywords de la configuracion activa: manda la
consulta que llega por parametro.

Cada fuente devuelve el mismo sobre minimo (source, kind, id, title, url,
published_at, author, description, image_url, metrics) para que el agente no
tenga que ramificar por fuente para pintar una lista.
"""

import asyncio
import html
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from src.core.logging_config import get_logger
from src.core.use_cases import sync_bing_news as bing_uc
from src.core.use_cases import sync_google_news as news_uc
from src.infrastructure.database.settings import settings
from src.infrastructure.external.bing_news_api import BingNewsFetcher

logger = get_logger(__name__)

REQUEST_TIMEOUT = 20.0
SNIPPET_CHARS = 400
MAX_LIMIT = 25

YOUTUBE_API = "https://youtube.googleapis.com/youtube/v3"
GITHUB_API = "https://api.github.com"
HUGGINGFACE_API = "https://huggingface.co/api/papers/search"

# search.list de YouTube cuesta 100 unidades por llamada; videos.list y
# channels.list cuestan 1 cada una. Se declara en la respuesta para que el
# agente sepa cuanto esta gastando de la cuota diaria (10.000 por defecto).
YOUTUBE_QUOTA_UNITS = 102

_TAG_RE = re.compile(r"<[^>]+>")
_ISO_DURATION = re.compile(
    r"^P(?:(?P<days>\d+)D)?"
    r"(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)


class LiveSearchError(RuntimeError):
    """La fuente externa no pudo responder. El texto es para el agente."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat().replace("+00:00", "Z") if moment else None


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _plain(value: str | None, *, limit: int = SNIPPET_CHARS) -> str:
    """Quita HTML y normaliza espacios: el agente no necesita markup."""
    text = html.unescape(_TAG_RE.sub(" ", value or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_iso_duration(value: str | None) -> int:
    """'PT1H2M3S' -> 3723. Devuelve 0 si no se puede parsear."""
    match = _ISO_DURATION.match(value or "")
    if not match:
        return 0
    parts = {name: int(raw or 0) for name, raw in match.groupdict().items()}
    return (
        parts["days"] * 86_400
        + parts["hours"] * 3_600
        + parts["minutes"] * 60
        + parts["seconds"]
    )


def _best_thumbnail(snippet: dict) -> str | None:
    thumbnails = snippet.get("thumbnails") or {}
    for size in ("maxres", "standard", "high", "medium", "default"):
        url = (thumbnails.get(size) or {}).get("url")
        if url:
            return url
    return None


def _item(
    *,
    source: str,
    kind: str,
    item_id: str | None,
    title: str | None,
    url: str | None,
    published_at: datetime | None = None,
    author: str | None = None,
    description: str | None = None,
    image_url: str | None = None,
    metrics: dict | None = None,
    extra: dict | None = None,
) -> dict:
    """Sobre comun de un resultado. Las claves existen siempre, aunque sean null."""
    return {
        "source": source,
        "kind": kind,
        "id": item_id,
        "title": title or "",
        "url": url or "",
        "published_at": _iso(published_at),
        "author": author or "",
        "description": description or "",
        "image_url": image_url,
        "metrics": metrics or {},
        "extra": extra or {},
        "untrusted": True,
    }


# ────────────────────────────────── YouTube ──────────────────────────────────


async def _youtube_video_details(
    client: httpx.AsyncClient, video_ids: list[str]
) -> dict[str, dict]:
    if not video_ids:
        return {}
    try:
        response = await client.get(
            f"{YOUTUBE_API}/videos",
            params={
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(video_ids[:50]),
                "key": settings.youtube_api_key,
            },
        )
    except httpx.HTTPError as exc:
        logger.warning("YouTube videos.list fallo: %s", exc)
        return {}

    if response.status_code != 200:
        logger.warning("YouTube videos.list devolvio %s", response.status_code)
        return {}

    return {item["id"]: item for item in response.json().get("items", []) if item.get("id")}


async def _youtube_channel_details(
    client: httpx.AsyncClient, channel_ids: list[str]
) -> dict[str, dict]:
    if not channel_ids:
        return {}
    try:
        response = await client.get(
            f"{YOUTUBE_API}/channels",
            params={
                "part": "snippet,statistics",
                "id": ",".join(channel_ids[:50]),
                "key": settings.youtube_api_key,
            },
        )
    except httpx.HTTPError as exc:
        logger.warning("YouTube channels.list fallo: %s", exc)
        return {}

    if response.status_code != 200:
        logger.warning("YouTube channels.list devolvio %s", response.status_code)
        return {}

    return {item["id"]: item for item in response.json().get("items", []) if item.get("id")}


def _youtube_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
        reason = ((payload.get("error") or {}).get("errors") or [{}])[0].get("reason", "")
        message = (payload.get("error") or {}).get("message", "")
    except ValueError:
        reason, message = "", ""

    if reason == "quotaExceeded":
        return (
            "La cuota diaria de la API de YouTube esta agotada. Se reinicia a "
            "medianoche hora del Pacifico (08:00 UTC). Mientras tanto busca en "
            "las otras fuentes."
        )
    return f"YouTube devolvio HTTP {response.status_code}. {message or reason}".strip()


async def search_youtube(
    query: str,
    *,
    limit: int = 8,
    language: str | None = None,
    since_days: int | None = None,
    include_channels: bool = True,
) -> list[dict]:
    """Videos, shorts y canales para un tema.

    Una sola llamada a search.list con `type=video,channel` (100 unidades) mas
    los enriquecimientos (1 unidad cada uno): asi el buscador no gasta la cuota
    como el sync, que hace una peticion por keyword e idioma.
    """
    if not settings.youtube_api_key:
        raise LiveSearchError(
            "YOUTUBE_API_KEY no esta configurada en el backend, asi que no se "
            "puede buscar en YouTube en vivo. Usa las otras fuentes."
        )

    params: dict[str, Any] = {
        "part": "snippet",
        "q": query,
        "type": "video,channel" if include_channels else "video",
        "order": "relevance",
        "maxResults": min(50, max(limit * 3, 12)),
        "key": settings.youtube_api_key,
    }
    if language:
        params["relevanceLanguage"] = language
        params["regionCode"] = "US" if language.startswith("en") else "MX"
    if since_days:
        params["publishedAfter"] = (
            _now() - timedelta(days=max(1, since_days))
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT, headers={"User-Agent": "Radar/1.0"}
        ) as client:
            response = await client.get(f"{YOUTUBE_API}/search", params=params)
            if response.status_code != 200:
                raise LiveSearchError(_youtube_error(response))

            entries = response.json().get("items", [])
            video_ids = [
                (entry.get("id") or {}).get("videoId")
                for entry in entries
                if (entry.get("id") or {}).get("kind") == "youtube#video"
            ]
            channel_ids = [
                (entry.get("id") or {}).get("channelId")
                for entry in entries
                if (entry.get("id") or {}).get("kind") == "youtube#channel"
            ]
            video_ids = [i for i in video_ids if i]
            channel_ids = [i for i in channel_ids if i]

            videos_detail, channels_detail = await asyncio.gather(
                _youtube_video_details(client, video_ids),
                _youtube_channel_details(client, channel_ids),
            )
    except httpx.HTTPError as exc:
        raise LiveSearchError(f"YouTube no respondio: {exc}") from exc

    results: list[dict] = []
    videos: list[dict] = []
    channels: list[dict] = []

    for entry in entries:
        kind = (entry.get("id") or {}).get("kind")
        snippet = entry.get("snippet") or {}
        detail = videos_detail.get((entry.get("id") or {}).get("videoId") or "", {})
        full = detail.get("snippet") or snippet
        stats = detail.get("statistics") or {}
        content = detail.get("contentDetails") or {}

        if kind == "youtube#video":
            video_id = (entry.get("id") or {}).get("videoId")
            if not video_id:
                continue
            seconds = parse_iso_duration(content.get("duration"))
            live = full.get("liveBroadcastContent") == "live"
            # No hay bandera oficial de "short" en la API: la duracion es la
            # unica senal fiable sin descargar el video.
            video_kind = "live" if live else ("short" if 0 < seconds <= 180 else "video")
            videos.append(
                _item(
                    source="youtube",
                    kind=video_kind,
                    item_id=video_id,
                    title=full.get("title") or snippet.get("title"),
                    url=f"https://www.youtube.com/watch?v={video_id}",
                    published_at=_parse_iso(full.get("publishedAt") or snippet.get("publishedAt")),
                    author=full.get("channelTitle") or snippet.get("channelTitle"),
                    description=_plain(full.get("description") or snippet.get("description")),
                    image_url=_best_thumbnail(full) or _best_thumbnail(snippet),
                    metrics={
                        "views": _int(stats.get("viewCount")),
                        "likes": _int(stats.get("likeCount")),
                        "comments": _int(stats.get("commentCount")),
                    },
                    extra={
                        "duration_seconds": seconds,
                        "channel_id": full.get("channelId") or snippet.get("channelId"),
                        "shorts_url": (
                            f"https://www.youtube.com/shorts/{video_id}"
                            if video_kind == "short"
                            else None
                        ),
                    },
                )
            )
            continue

        if kind == "youtube#channel":
            channel_id = (entry.get("id") or {}).get("channelId")
            if not channel_id:
                continue
            detail_channel = channels_detail.get(channel_id) or {}
            channel_snippet = detail_channel.get("snippet") or snippet
            channel_stats = detail_channel.get("statistics") or {}
            channels.append(
                _item(
                    source="youtube",
                    kind="channel",
                    item_id=channel_id,
                    title=channel_snippet.get("title") or snippet.get("title"),
                    url=f"https://www.youtube.com/channel/{channel_id}",
                    published_at=_parse_iso(
                        channel_snippet.get("publishedAt") or snippet.get("publishedAt")
                    ),
                    author=channel_snippet.get("title") or snippet.get("channelTitle"),
                    description=_plain(
                        channel_snippet.get("description") or snippet.get("description")
                    ),
                    image_url=_best_thumbnail(channel_snippet) or _best_thumbnail(snippet),
                    metrics={
                        "subscribers": _int(channel_stats.get("subscriberCount")),
                        "videos": _int(channel_stats.get("videoCount")),
                        "views": _int(channel_stats.get("viewCount")),
                    },
                    extra={
                        "custom_url": channel_snippet.get("customUrl"),
                        "country": channel_snippet.get("country"),
                    },
                )
            )

    results = videos[: max(1, limit)]
    if include_channels:
        results += channels[: max(1, limit)]
    return results


# ─────────────────────────────────── GitHub ───────────────────────────────────


async def search_github(
    query: str,
    *,
    limit: int = 8,
    language: str | None = None,
    since_days: int | None = None,
) -> list[dict]:
    """Repositorios por relevancia/estrellas, sin filtros de la config activa."""
    search = query.strip()
    if language:
        search += f" language:{language}"
    if since_days:
        cutoff = (_now() - timedelta(days=max(1, since_days))).strftime("%Y-%m-%d")
        search += f" pushed:>={cutoff}"

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Radar/1.0",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"

    try:
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT, headers=headers, follow_redirects=True
        ) as client:
            response = await client.get(
                f"{GITHUB_API}/search/repositories",
                params={
                    "q": search,
                    "sort": "stars",
                    "order": "desc",
                    "per_page": max(1, min(limit, 50)),
                },
            )
    except httpx.HTTPError as exc:
        raise LiveSearchError(f"GitHub no respondio: {exc}") from exc

    if response.status_code == 403 and "rate limit" in response.text.lower():
        raise LiveSearchError(
            "GitHub agoto el limite de peticiones. Sin GITHUB_TOKEN la API solo "
            "permite 60/hora; configura el token en el backend para subir a 5.000."
        )
    if response.status_code == 422:
        raise LiveSearchError(
            f"GitHub rechazo la consulta {search!r} (HTTP 422). Prueba una "
            "busqueda mas simple."
        )
    if response.status_code != 200:
        raise LiveSearchError(f"GitHub devolvio HTTP {response.status_code}.")

    results: list[dict] = []
    for repo in response.json().get("items", []):
        results.append(
            _item(
                source="github",
                kind="repo",
                item_id=str(repo.get("id")) if repo.get("id") is not None else None,
                title=repo.get("full_name"),
                url=repo.get("html_url"),
                published_at=_parse_iso(repo.get("updated_at") or repo.get("pushed_at")),
                author=(repo.get("owner") or {}).get("login"),
                description=_plain(repo.get("description")),
                image_url=(repo.get("owner") or {}).get("avatar_url"),
                metrics={
                    "stars": repo.get("stargazers_count"),
                    "forks": repo.get("forks_count"),
                    "open_issues": repo.get("open_issues_count"),
                },
                extra={
                    "language": repo.get("language"),
                    "topics": (repo.get("topics") or [])[:10],
                    "license": ((repo.get("license") or {}).get("spdx_id")),
                    "created_at": repo.get("created_at"),
                    "pushed_at": repo.get("pushed_at"),
                },
            )
        )
    return results


# ─────────────────────────────────── Papers ───────────────────────────────────


async def search_papers(
    query: str,
    *,
    limit: int = 8,
    since_days: int | None = None,
) -> list[dict]:
    """Papers de Hugging Face por relevancia.

    Ojo: `/api/papers/search` ordena por relevancia, no por fecha, y suele
    devolver papers antiguos. `since_days` se aplica en cliente.
    """
    try:
        async with httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": "Radar/1.0", "Accept": "application/json"},
        ) as client:
            response = await client.get(
                HUGGINGFACE_API,
                params={"q": query, "limit": max(1, min(limit * 3, 50))},
            )
    except httpx.HTTPError as exc:
        raise LiveSearchError(f"Hugging Face no respondio: {exc}") from exc

    if response.status_code != 200:
        raise LiveSearchError(
            f"Hugging Face devolvio HTTP {response.status_code}."
        )

    payload = response.json()
    entries = payload if isinstance(payload, list) else []
    cutoff = (
        _now() - timedelta(days=max(1, since_days)) if since_days else None
    )

    results: list[dict] = []
    for entry in entries:
        paper = entry.get("paper") or entry
        if not isinstance(paper, dict):
            continue
        published = _parse_iso(paper.get("publishedAt"))
        if cutoff and published and published < cutoff:
            continue
        paper_id = paper.get("id")
        if not paper_id:
            continue
        authors = [
            (author.get("name") or (author.get("user") or {}).get("fullname") or "").strip()
            for author in (paper.get("authors") or [])
            if isinstance(author, dict)
        ]
        results.append(
            _item(
                source="papers",
                kind="paper",
                item_id=str(paper_id),
                title=paper.get("title"),
                url=f"https://huggingface.co/papers/{paper_id}",
                published_at=published,
                author=", ".join(a for a in authors[:3] if a),
                description=_plain(paper.get("summary") or paper.get("ai_summary")),
                metrics={"upvotes": _int(paper.get("upvotes"))},
                extra={
                    "authors": [a for a in authors if a][:10],
                    "ai_summary": _plain(paper.get("ai_summary"), limit=600),
                    "ai_keywords": (paper.get("ai_keywords") or [])[:10],
                    "arxiv_url": f"https://arxiv.org/abs/{paper_id}",
                },
            )
        )
        if len(results) >= limit:
            break
    return results


# ──────────────────────────────────── News ────────────────────────────────────


def _news_market(language: str | None) -> str:
    lang = (language or "es").split("-")[0].lower()
    return f"{lang}-{'US' if lang == 'en' else 'MX'}"


async def search_news(
    query: str,
    *,
    limit: int = 8,
    language: str | None = None,
    since_days: int | None = None,
) -> list[dict]:
    """Titulares de Bing News para el tema, sin descargar el cuerpo del medio."""
    try:
        entries = await BingNewsFetcher().search_live(
            query, limit=max(1, limit * 2), language=language or "es"
        )
    except httpx.HTTPError as exc:
        raise LiveSearchError(f"Bing News no respondio: {exc}") from exc

    cutoff = (
        _now() - timedelta(days=max(1, since_days)) if since_days else None
    )
    results: list[dict] = []
    seen: set[str] = set()

    for entry in entries:
        link = bing_uc.decode_publisher_url(entry.get("link") or "")
        title = _plain(entry.get("title"), limit=300)
        if not link or not title or link in seen:
            continue
        seen.add(link)

        published = news_uc.parse_pub_date(entry, _now())
        if cutoff and published < cutoff:
            continue

        source = entry.get("source") or {}
        publisher = source.get("title") if isinstance(source, dict) else ""
        results.append(
            _item(
                source="news",
                kind="article",
                item_id=news_uc.build_article_id(link),
                title=title,
                url=link,
                published_at=published,
                author=publisher,
                description=_plain(entry.get("summary")),
                image_url=None,
                extra={"publisher_url": source.get("href") if isinstance(source, dict) else None},
            )
        )
        if len(results) >= limit:
            break

    return results


# ─────────────────────────────────── dispatch ───────────────────────────────────


async def search_source(
    source: str,
    query: str,
    *,
    limit: int = 8,
    language: str | None = None,
    since_days: int | None = None,
    include_channels: bool = True,
) -> list[dict]:
    """Ejecuta la busqueda de una fuente. Lanza LiveSearchError si falla."""
    if source == "youtube":
        return await search_youtube(
            query,
            limit=limit,
            language=language,
            since_days=since_days,
            include_channels=include_channels,
        )
    if source == "github":
        return await search_github(
            query, limit=limit, language=language, since_days=since_days
        )
    if source == "papers":
        return await search_papers(query, limit=limit, since_days=since_days)
    if source == "news":
        return await search_news(
            query, limit=limit, language=language, since_days=since_days
        )
    raise LiveSearchError(f"Fuente desconocida: {source!r}")
