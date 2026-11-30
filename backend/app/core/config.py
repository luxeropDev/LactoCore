"""Application configuration loaded from environment variables."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # env_ignore_empty: "VAR=" in docker-compose/.env means "not set", not an invalid value
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore", env_ignore_empty=True)

    app_name: str = "LactoCore"
    farm_name: str = "Молочная ферма, Северо-Казахстанская область"
    environment: str = "development"

    # The Docker Compose stack passes DATABASE_URL explicitly; this default serves local development without Docker.
    database_url: str = "postgresql+psycopg://lactocore:lactocore@localhost:5432/lactocore"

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
    # Demo accounts with a published password. Never enable in production.
    seed_demo_users: bool | None = None  # default: on outside production
    # Judge/demo convenience: role selector on the login page that signs in as one of the seeded demo accounts without
    # typing a password. Off by default; refused in production; requires the demo accounts (SEED_DEMO_USERS).
    # Tokens issued this way carry a "demo" claim and stop working as soon as DEMO_MODE is switched off.
    demo_mode: bool = False
    seed_replace_demo: bool = False  # allow SEED_IMPORT_PATH to replace demo data already in the database
    seed_import_path: str | None = None  # path to the real workbook to import on first start
    # Run the first-start workbook import as a background job (the API starts serving immediately and
    # /api/health/ready reports progress). Off = import inline before the API starts (CLI / tests).
    seed_in_background: bool = False
    max_upload_mb: int = 40
    farm_timezone: str = "Asia/Almaty"

    # Local ML (CPU only, no external services). Artifacts are versioned files + a DB registry.
    ml_artifact_dir: Path = BASE_DIR / "data" / "ml"
    ml_seed: int = 42
    ml_auto_infer_after_import: bool = True
    # Queue one training job (deploying only models that pass the quality gate) when no model exists yet.
    # Runs in the background worker after start-up — never blocks the API.
    ml_train_on_start: bool = False
    # In-process worker threads that execute DB-queued background jobs (0 = only the CLI worker runs them).
    job_worker_threads: int = 1
    job_stale_minutes: int = 30

    # AI provider (optional). provider: none | openai | openrouter | compatible
    ai_provider: str = "none"
    ai_api_key: str | None = None
    ai_model: str = "gpt-4o-mini"
    ai_base_url: str | None = None
    ai_timeout_seconds: float = 20.0
    ai_query_timeout_ms: int = 5000
    ai_max_rows: int = 200
    # Optional: connection string of a database role that only has SELECT on business tables.
    ai_database_url: str | None = None
    # Phase 4: optional external provider configured from the UI. The API key is stored encrypted (Fernet) with this
    # key; without it, keys can only come from AI_API_KEY in the environment. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    ai_secrets_key: str | None = None
    # Hosts on private networks that may be used as provider endpoints (e.g. a self-hosted model server); everything
    # else must resolve to public addresses over HTTPS (SSRF protection). Comma-separated host names.
    ai_provider_allowed_hosts: str = ""
    ai_rate_per_minute: int = 30
    ai_rate_per_hour: int = 400

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in ("production", "prod")

    @property
    def demo_users_enabled(self) -> bool:
        return (not self.is_production) if self.seed_demo_users is None else self.seed_demo_users

    def validate_runtime(self) -> list[str]:
        """Problems that make a production start unsafe (empty list = OK)."""
        problems = []
        weak = {"change-me-in-production-please-32-bytes-min", "change-me-to-a-long-random-string-at-least-32-chars",
                "please-change-this-secret-in-env-file-0123456789"}
        if self.is_production:
            if self.jwt_secret in weak or len(self.jwt_secret) < 32:
                problems.append("JWT_SECRET не задан или слишком короткий (нужно ≥ 32 случайных символов)")
            if self.demo_users_enabled:
                problems.append("SEED_DEMO_USERS=true недопустимо в production: демо-пароль опубликован")
            if self.demo_mode:
                problems.append("DEMO_MODE=true недопустимо в production: вход по выбору роли без пароля")
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE должен быть true в production (только HTTPS)")
        return problems

    @property
    def demo_login_enabled(self) -> bool:
        """Password-less role selector: explicit DEMO_MODE, never in production, only with the seeded demo accounts."""
        return self.demo_mode and not self.is_production and self.demo_users_enabled

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def ai_enabled(self) -> bool:
        return self.ai_provider != "none" and bool(self.ai_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
