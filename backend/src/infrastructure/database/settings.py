from typing import Annotated, Self

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_ASYNC_PG_DRIVER = "postgresql+asyncpg"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = ""
    sql_echo: bool = False

    youtube_api_key: str = ""
    # Sin token el rate limit de GitHub es 60 req/h; con token, 5000.
    github_token: str = ""

    rapidapi_key: str = ""
    rapidapi_host: str = "youtube-transcript3.p.rapidapi.com"
    rapidapi_timeout: float = 30.0
    rapidapi_transcript_budget: int = 100

    app_env: str = "development"
    app_port: int = 8000
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:4200"]

    sync_interval_minutes: int = 60
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _explain_missing_database_url(self) -> Self:
        if self.database_url.strip():
            return self

        raise ValueError(
            "Falta la variable de entorno DATABASE_URL. "
            "En local: ponla en backend/.env. "
            "En Railway: abre el servicio del backend -> pestana Variables -> "
            "'+ New Variable' -> tipo 'Reference' -> elige tu servicio de "
            "PostgreSQL -> elige DATABASE_URL. Si prefieres pegarla a mano, "
            "copia la URL de la pestana Variables del propio Postgres; se "
            "acepta en formato postgres:// o postgresql://."
        )

    @field_validator("database_url")
    @classmethod
    def _force_asyncpg_driver(cls, value: str) -> str:
        if not value:
            return value

        url = value.strip()
        if not url:
            return url

        scheme, sep, rest = url.partition("://")
        if not sep:
            # URL sin esquema explicito: se asume Postgres.
            return f"{_ASYNC_PG_DRIVER}://{url}"

        if scheme in ("postgres", "postgresql", "postgresql+psycopg2", "postgres+psycopg2"):
            return f"{_ASYNC_PG_DRIVER}://{rest}"
        if scheme == "postgres+asyncpg":
            return f"{_ASYNC_PG_DRIVER}://{rest}"
        if scheme == _ASYNC_PG_DRIVER:
            return url

        return url

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value):
        """Acepta JSON o lista separada por comas/espacios."""
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                import json

                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    # JSON roto: mejor una lista utilizable que un crash.
                    raw = raw.strip("[]")
            return [part.strip().strip("\"'") for part in raw.split(",") if part.strip()]
        return value


# Instancia global — se importa desde cualquier lado
settings = Settings()