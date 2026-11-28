"""Pydantic schemas for Gmail OAuth 2.0 and Email Management (Module B)."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class OAuthAuthorizeResponse(BaseModel):
    account_id: int
    authorization_url: str
    scopes: list[str]


class OAuthConnectRequest(BaseModel):
    """Store OAuth 2.0 tokens obtained via authorized Google OAuth consent flow."""

    access_token: str = Field(..., min_length=10)
    refresh_token: str | None = None
    scopes: list[str] = Field(
        default_factory=lambda: ["https://www.googleapis.com/auth/gmail.readonly"]
    )
    expires_in_seconds: int = Field(default=3600, ge=60)


class OAuthStatusResponse(BaseModel):
    account_id: int
    email: str
    connected: bool
    status: str
    scopes: list[str]
    token_expires_at: datetime | None
    last_refreshed_at: datetime | None


class SyncedEmailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account: str
    gmail_message_id: str
    sender: str
    subject: str
    snippet: str | None
    category: str
    verification_code: str | None
    received_at: datetime


class EmailSyncRequest(BaseModel):
    query: str | None = Field(default=None, description="Gmail search query (e.g. 'from:service@example.com')")
    max_results: int = Field(default=20, ge=1, le=100)


class EmailSyncResult(BaseModel):
    account_id: int
    email: str
    status: str
    messages_fetched: int
    error_category: str | None = None
    error_detail: str | None = None
    emails: list[SyncedEmailResponse] = Field(default_factory=list)
