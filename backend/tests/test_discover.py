"""Tests del buscador en vivo (MCP `radar_discover`).

La red no se toca: se sustituye `live_search.search_source` y así se prueba lo
que importa — el reparto por fuente, los fallos parciales, la caché y el
contrato de respuesta.
"""

from datetime import datetime, timezone

import pytest

from src.application.services import discover_service as svc
from src.infrastructure.external import live_search
from src.presentation.routers import discover_router


@pytest.fixture(autouse=True)
def _clean_cache():
    svc.clear_cache()
    yield
    svc.clear_cache()


# ─────────────────────────────── lógica pura ───────────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("PT45S", 45),
        ("PT1M30S", 90),
        ("PT1H2M3S", 3723),
        ("P1DT2H", 93_600),
        ("", 0),
        (None, 0),
        ("basura", 0),
    ],
)
def test_parse_iso_duration(raw, expected):
    assert live_search.parse_iso_duration(raw) == expected


def test_parse_sources_accepts_all_and_lists():
    assert svc.parse_sources("all") == list(svc.VALID_SOURCES)
    assert svc.parse_sources(None) == list(svc.VALID_SOURCES)
    assert svc.parse_sources("youtube, github,github") == ["youtube", "github"]


def test_parse_sources_rejects_unknown():
    with pytest.raises(ValueError, match="desconocida"):
        svc.parse_sources("youtube,twitter")


def test_item_is_untrusted_and_keeps_contract():
    item = live_search._item(
        source="github",
        kind="repo",
        item_id="1",
        title="x/y",
        url="https://github.com/x/y",
    )
    assert item["untrusted"] is True
    assert item["metrics"] == {}
    assert item["extra"] == {}
    # Las claves existen siempre, aunque el valor sea None.
    assert item["published_at"] is None


def test_plain_strips_html_and_truncates():
    assert live_search._plain("<p>Hola <b>mundo</b></p>") == "Hola mundo"
    assert len(live_search._plain("x" * 900, limit=10)) == 10


# ────────────────────────────── orquestación ──────────────────────────────


async def test_search_groups_results_and_counts(monkeypatch):
    calls: list[str] = []

    async def fake(source, query, **kwargs):
        calls.append(source)
        return [
            live_search._item(
                source=source,
                kind="x",
                item_id="1",
                title=f"{source}:{query}",
                url="https://example.com",
            )
        ]

    monkeypatch.setattr(live_search, "search_source", fake)

    payload = await svc.DiscoverService(cache_ttl=0).search(
        "agentes", sources=["youtube", "github"], limit=5
    )

    assert calls == ["youtube", "github"]
    assert payload["counts"] == {"youtube": 1, "github": 1}
    assert payload["sources"]["youtube"]["items"][0]["title"] == "youtube:agentes"
    assert payload["errors"] == {}


async def test_one_failing_source_does_not_break_the_rest(monkeypatch):
    async def fake(source, query, **kwargs):
        if source == "youtube":
            raise live_search.LiveSearchError("cuota agotada")
        return []

    monkeypatch.setattr(live_search, "search_source", fake)

    payload = await svc.DiscoverService(cache_ttl=0).search(
        "agentes", sources=["youtube", "news"], limit=5
    )

    assert payload["errors"] == {"youtube": "cuota agotada"}
    assert payload["counts"] == {"youtube": 0, "news": 0}
    assert payload["sources"]["news"]["error"] is None


async def test_search_requires_a_query():
    with pytest.raises(ValueError, match="Falta"):
        await svc.DiscoverService().search("   ")


async def test_cache_avoids_a_second_http_call(monkeypatch):
    calls = {"n": 0}

    async def fake(source, query, **kwargs):
        calls["n"] += 1
        return []

    monkeypatch.setattr(live_search, "search_source", fake)
    service = svc.DiscoverService(cache_ttl=300)

    first = await service.search("agentes", sources=["github"])
    second = await service.search("agentes", sources=["github"])

    assert calls["n"] == 1
    assert first["sources"]["github"]["cached"] is False
    assert second["sources"]["github"]["cached"] is True


async def test_errors_are_not_cached(monkeypatch):
    calls = {"n": 0}

    async def fake(source, query, **kwargs):
        calls["n"] += 1
        raise live_search.LiveSearchError("boom")

    monkeypatch.setattr(live_search, "search_source", fake)
    service = svc.DiscoverService(cache_ttl=300)

    await service.search("agentes", sources=["github"])
    await service.search("agentes", sources=["github"])

    assert calls["n"] == 2


async def test_limit_is_clamped_to_the_ceiling(monkeypatch):
    seen = {}

    async def fake(source, query, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(live_search, "search_source", fake)

    await svc.DiscoverService(cache_ttl=0).search(
        "agentes", sources=["github"], limit=999
    )

    assert seen["limit"] == live_search.MAX_LIMIT


# ─────────────────────────────── router ───────────────────────────────


async def test_router_returns_400_for_unknown_source():
    with pytest.raises(Exception) as exc:
        await discover_router.discover(
            q="agentes", sources="youtube,reddit", limit=5, language=None,
            since_days=None, include_channels=True,
        )
    assert getattr(exc.value, "status_code", None) == 400
