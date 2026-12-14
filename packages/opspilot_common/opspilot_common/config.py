from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_env: str = "local"
    log_level: str = "INFO"

    # Authentication (HS256 JWT for agent & admin identities)
    auth_secret_key: str = "dev-only-change-me-in-production-32bytes"
    auth_token_ttl_minutes: int = 480
    agent_demo_passcode: str = "opspilot-dev"

    # Server-side Policy Guardrails
    refund_window_days: int = 7
    late_delivery_days: int = 10
    max_auto_refund_paise: int = 2_500_000  # ₹25,000 cap
    max_trial_extend_days: int = 14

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
