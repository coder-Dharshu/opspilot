from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_env: str = "local"
    log_level: str = "INFO"

    # PostgreSQL + pgvector
    database_url: str = "postgresql+asyncpg://opspilot:opspilot@localhost:5432/opspilot"
    db_pool_size: int = 10
    db_max_overflow: int = 10

    # Queue (AWS SQS or LocalStack SQS)
    aws_region: str = "ap-south-1"
    sqs_queue_url: str = "http://localhost:4566/000000000000/opspilot-tickets"
    aws_endpoint_url: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None

    # AI / Gemini
    llm_provider: str = "auto"  # auto | gemini | mock
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    embedding_model: str = "gemini-embedding-001"
    embedding_dimensions: int = 768

    # CORS
    cors_origins: str = "http://localhost:3000"

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("+asyncpg", "")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
