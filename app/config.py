"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized configuration for Gmail Fleet Manager."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Gmail Fleet Manager"
    app_env: str = "development"
    debug: bool = True

    # Defaults to local SQLite so local dev works out of the box;
    # Docker and production override this with PostgreSQL.
    database_url: str = "sqlite:///./gmail_fleet.db"

    # Security & RBAC
    encryption_key: str = ""
    admin_api_key: str = "dev-admin-key"
    operator_api_key: str = "dev-operator-key"
    viewer_api_key: str = "dev-viewer-key"

    # Google OAuth 2.0 (Gmail API)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/gmail/oauth/callback"

    # Google Workspace Admin SDK
    google_workspace_service_account_file: str = ""
    google_workspace_delegated_admin: str = ""
    google_workspace_customer_id: str = "my_customer"

    # Background tasks
    redis_url: str = "redis://localhost:6379/0"


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
