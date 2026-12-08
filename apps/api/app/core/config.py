from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root `.env` so running commands from `apps/api` or root works identically.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_ROOT_ENV = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=(str(_ROOT_ENV), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CareerPilot API"
    app_env: str = "development"
    app_base_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"
    demo_mode: bool = False

    # Database & Supabase
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/careerpilot"
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""

    # Redis
    redis_url: str = "redis://redis:6379/0"

    # AI Gateway
    llm_provider: str = "ollama"
    llm_api_key: str = ""
    # OpenAI-compatible endpoint for the optional free tier (Groq, Gemini, ...).
    llm_api_base_url: str = "https://api.groq.com/openai/v1"
    llm_model_fast: str = "llama3.2:3b"
    llm_model_smart: str = "llama3.2:3b"
    embedding_model: str = "nomic-embed-text"
    ollama_base_url: str = "http://ollama:11434"
    llm_record: bool = False

    # Telegram
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = "dev-telegram-secret"
    telegram_mode: str = "polling"

    # n8n
    n8n_api_token: str = "dev-n8n-token"
    n8n_webhook_url: str = ""
    n8n_webhook_hmac_secret: str = "dev-hmac-secret"

    # Apply Assistant
    apply_assist_headless: bool = False
    apply_assist_allowed_hosts: str = (
        "boards.greenhouse.io,job-boards.greenhouse.io,jobs.lever.co,localhost"
    )

    # Outbound email. Registration owns its own mail and its own one-time
    # codes, so Supabase never sends anything: its template, sender and
    # per-hour cap stop being ours to work around.
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_from_name: str = "CareerPilot"

    # One-time codes for email verification.
    otp_length: int = 6
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    otp_resend_seconds: int = 60
    # Peppers the stored code digests. Left empty it falls back to the
    # service role key, which is always present and server-only.
    otp_pepper: str = ""

    # Monitoring
    sentry_dsn: str = ""
    discovery_interval_hours: int = 6
    cv_renderer: str = "latex"

    @property
    def otp_hash_key(self) -> str:
        """Key the one-time code digests are peppered with.

        A plain digest of a six-digit code is reversible offline in
        milliseconds, so the key is what makes a leak of the table useless on
        its own.
        """
        return self.otp_pepper or self.supabase_service_role_key

    @property
    def mail_sender(self) -> str:
        """The From address. Gmail rejects one it did not authenticate, so the
        SMTP username is the right default rather than something invented."""
        return (self.smtp_from or self.smtp_user).strip()

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize postgres:// or postgresql:// URIs to use the psycopg v3 driver."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def cors_origins(self) -> list[str]:
        return [self.app_base_url, "http://localhost:3000", "http://127.0.0.1:3000"]


settings = Settings()
