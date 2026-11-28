"""OAuth 2.0 connection ORM model with encrypted token fields."""

from datetime import datetime, timezone
from enum import Enum
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class OAuthStatus(str, Enum):
    """Lifecycle status for an OAuth 2.0 grant."""

    CONNECTED = "connected"
    EXPIRED = "expired"
    REVOKED = "revoked"
    REAUTH_REQUIRED = "reauthorization_required"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OAuthConnection(Base):
    """Stores encrypted OAuth 2.0 tokens and minimal scopes for an account."""

    __tablename__ = "oauth_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), default="google", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=OAuthStatus.CONNECTED.value, nullable=False)
    scopes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    # Always encrypted via SecretManager before persistence
    encrypted_access_token: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)

    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    account = relationship("Account", back_populates="oauth_connection")
