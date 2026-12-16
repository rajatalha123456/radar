"""Application configuration. Secrets come only from environment variables (CORE-03, NFR-02)."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"  # development | test | production
    app_secret_key: str = Field(default="change-me-in-production-please-32+chars")
    app_timezone: str = "Asia/Karachi"
    app_base_url: str = "http://localhost:3000"

    database_url: str = "postgresql+psycopg://novu:novu@localhost:5432/novu"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str | None = None

    # Auth
    jwt_ttl_minutes: int = 12 * 60
    cookie_secure: bool = True
    login_max_attempts: int = 5
    login_window_seconds: int = 15 * 60

    # Seed admin
    admin_email: str = "admin@novulabs.net"
    admin_password: str | None = None
    admin_name: str = "Administrator"

    # Files
    file_storage_dir: Path = Path("/data/files")
    max_upload_mb: int = 25
    # Call recordings (AA-05) are larger than documents; they have their own limit.
    max_audio_mb: int = 300
    # Shared secret for the novulabs.net Quick Inquiry webhook (AA-01). Unset = webhook off.
    inquiry_webhook_secret: str | None = None
    # Product Lane outreach (PL-04). False = sequences run fully but nothing goes out over
    # SMTP; each message is stored with status "simulated". Turn on only after review.
    outreach_sending_enabled: bool = False

    # AI (free tiers only; see docs/DECISIONS.md)
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ai_backoff_base_seconds: float = 2.0
    ai_max_wait_seconds: float = 60.0

    # Notifications
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "Novu Deal Radar <noreply@novulabs.net>"
    smtp_starttls: bool = True
    # Implicit TLS (port 465, the cPanel / Hostidium default). Off = plain + STARTTLS (587).
    smtp_ssl: bool = False
    telegram_bot_token: str | None = None
    slack_webhook_url: str | None = None
    whatsapp_enabled: bool = False

    # OCR
    tesseract_langs: str = "eng+urd"

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


# Passwords that appear in this repository (dev defaults, examples): never accepted in production.
KNOWN_DEFAULT_PASSWORDS = frozenset(
    {"admin-local-12345", "e2e-password-12345", "change-me", "changeme", "password", "admin"}
)
MIN_ADMIN_PASSWORD = 12


def admin_password_problem(password: str | None) -> str | None:
    """Why ADMIN_PASSWORD may not be used in production, or None. Empty is fine: the seed then
    makes a random one and prints it once."""
    if not password:
        return None
    if password.strip().lower() in KNOWN_DEFAULT_PASSWORDS or password.lower().startswith("change"):
        return "ADMIN_PASSWORD is a known default; choose a new one or leave it empty"
    if len(password) < MIN_ADMIN_PASSWORD:
        return f"ADMIN_PASSWORD must have at least {MIN_ADMIN_PASSWORD} characters"
    return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
