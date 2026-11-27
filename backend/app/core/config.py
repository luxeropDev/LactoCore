"""Application configuration loaded from environment variables."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_name: str = "BoviID"
    farm_name: str = "Молочная ферма, Северо-Казахстанская область"
    environment: str = "development"

    database_url: str = "postgresql+psycopg://boviid:boviid@localhost:5432/boviid"

    jwt_secret: str = "change-me-in-production-please-32-bytes-min"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    cookie_secure: bool = False

    cors_origins: str = "http://localhost:3000"
    public_base_url: str = "http://localhost:3000"

    # Identifier settings: expected normalised INZh pattern
    inzh_pattern: str = r"^KZT\d{9}$"

    # Data / import
    import_dir: Path = BASE_DIR / "data" / "imports"
    demo_workbook_path: Path = BASE_DIR / "data" / "demo" / "Кейс 1. Набор данных (DEMO).xlsx"
    seed_demo: bool = True
    seed_import_path: str | None = None  # path to the real workbook to import on first start
    max_upload_mb: int = 40

    # AI provider (optional). provider: none | openai | openrouter | compatible
    ai_provider: str = "none"
    ai_api_key: str | None = None
    ai_model: str = "gpt-4o-mini"
    ai_base_url: str | None = None
    ai_timeout_seconds: float = 20.0
    ai_query_timeout_ms: int = 5000
    ai_max_rows: int = 200

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def ai_enabled(self) -> bool:
        return self.ai_provider != "none" and bool(self.ai_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
