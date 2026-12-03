"""Endpoints del buscador en vivo (sin tocar el feed ni la base de datos)."""

from fastapi import APIRouter, HTTPException, Query

from src.application.services.discover_service import (
    VALID_SOURCES,
    DiscoverService,
    parse_sources,
)

router = APIRouter()


@router.get("/discover")
async def discover(
    q: str = Query(
        ...,
        min_length=1,
        max_length=200,
        description="Tema a buscar (libre, no tiene que coincidir con la config).",
    ),
    sources: str = Query(
        "all",
        description=(
            "Fuentes separadas por coma: youtube, news, github, papers. "
            "'all' busca en las cuatro."
        ),
    ),
    limit: int = Query(
        8, ge=1, le=25, description="Resultados por fuente."
    ),
    language: str | None = Query(
        None,
        max_length=10,
        description="Código de idioma: 'es', 'en'. Aplica a YouTube y noticias.",
    ),
    since_days: int | None = Query(
        None,
        ge=1,
        le=365,
        description="Solo contenido de los últimos N días (cuando la fuente lo permite).",
    ),
    include_channels: bool = Query(
        True, description="En YouTube, incluir también canales además de videos."
    ),
):
    """Busca un tema AHORA contra las APIs externas.

    No escribe en la base ni respeta las keywords configuradas: devuelve lo que
    cada fuente tenga en este momento. Es el "buscador" que consume el MCP.
    """
    try:
        selected = parse_sources(sources)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        return await DiscoverService().search(
            q,
            sources=selected,
            limit=limit,
            language=language,
            since_days=since_days,
            include_channels=include_channels,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/discover/sources", include_in_schema=False)
async def discover_sources():
    """Fuentes que admite el buscador (útil para clientes que se autodescubren)."""
    return {"sources": list(VALID_SOURCES)}
