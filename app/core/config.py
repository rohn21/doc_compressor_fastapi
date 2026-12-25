"""Application configuration and settings using Pydantic Settings."""

from functools import lru_cache
from typing import Literal

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration parameters for document compressor."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    ENVIRONMENT: Literal["development", "testing", "production"] = "development"
    DEBUG: bool = False
    APP_NAME: str = "Document Compressor"
    APP_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"

    # Database parameters
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "document_compressor"
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_ECHO: bool = False

    # Explicit URI overrides
    DATABASE_URL: str | None = None
    ASYNC_DATABASE_URL: str | None = None

    # Redis and Queue / Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_PASSWORD: str | None = None
    CELERY_ENABLED: bool = False
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None
    CELERY_TASK_ALWAYS_EAGER: bool = False
    CELERY_MAX_RETRIES: int = 3
    CELERY_RETRY_BACKOFF_BASE: int = 5
    CELERY_TASK_TIME_LIMIT: int = 300
    CELERY_TASK_SOFT_TIME_LIMIT: int = 240

    # Storage parameters
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    LOCAL_STORAGE_DIR: str = "./storage"
    MAX_FILE_SIZE_MB: int = 50
    MAX_BATCH_FILES: int = 20
    MAX_IMAGE_PIXELS: int = 50_000_000
    MAX_PDF_PAGES: int = 500
    STORAGE_TTL_HOURS: int = 24
    STORAGE_CLEANUP_INTERVAL_MINUTES: int = 60

    # Security / Auth / CORS
    AUTH_ENABLED: bool = False
    API_KEYS: list[str] = []
    API_KEY_HASHES: list[str] = []
    TRUSTED_PROXY_IPS: list[str] = []
    CORS_ALLOWED_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:8000",
    ]
    CORS_ALLOW_CREDENTIALS: bool = False

    # Logging & Observability
    LOG_FORMAT: Literal["text", "json"] = "text"
    METRICS_ENABLED: bool = True

    # Rate Limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_BACKEND: Literal["memory", "redis"] = "memory"
    RATE_LIMIT_REDIS_URL: str | None = None
    RATE_LIMIT_KEY_PREFIX: str = "ratelimit"
    RATE_LIMIT_REQUESTS: int = 60
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_MAX_KEYS: int = 10_000

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sync_database_uri(self) -> str:
        """Synchronous database connection URI (used by Alembic and sync tools)."""
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return (
            f"postgresql+psycopg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@"
            f"{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def async_database_uri(self) -> str:
        """Asynchronous database connection URI (used by FastAPI runtime)."""
        if self.ASYNC_DATABASE_URL:
            return self.ASYNC_DATABASE_URL
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@"
            f"{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def celery_broker_uri(self) -> str:
        """Celery broker URI, defaulting to REDIS_URL."""
        return self.CELERY_BROKER_URL or self.REDIS_URL

    @computed_field  # type: ignore[prop-decorator]
    @property
    def celery_result_backend_uri(self) -> str:
        """Celery result backend URI, defaulting to REDIS_URL."""
        return self.CELERY_RESULT_BACKEND or self.REDIS_URL

    @computed_field  # type: ignore[prop-decorator]
    @property
    def rate_limit_redis_uri(self) -> str:
        """Redis URI for distributed rate limiting, defaulting to REDIS_URL."""
        return self.RATE_LIMIT_REDIS_URL or self.REDIS_URL


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
