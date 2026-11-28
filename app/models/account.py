"""Account Registry and Account Label ORM models."""

from datetime import datetime, timezone
from enum import Enum
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


class AccountType(str, Enum):
    """Supported Google account types."""

    PERSONAL = "personal"
    WORKSPACE = "workspace"


class AccountStatus(str, Enum):
    """Account health lifecycle states (Module E)."""

    ACTIVE = "active"
    PENDING = "pending"
    REAUTH_REQUIRED = "reauthorization_required"
    SUSPENDED = "suspended"
    UNKNOWN = "unknown"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Account(Base):
    """Central registry entry for a managed personal Gmail or Workspace account.

    Security note: Passwords and session cookies are NEVER stored here.
    """

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_type: Mapped[str] = mapped_column(
        String(32), default=AccountType.PERSONAL.value, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), default=AccountStatus.PENDING.value, nullable=False, index=True
    )

    # Security metadata (Module D) — no plaintext passwords or cookies
    recovery_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    two_fa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    workspace_domain: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    workspace_external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Health monitoring metadata (Module E)
    last_health_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    labels: Mapped[list["AccountLabel"]] = relationship(
        "AccountLabel", back_populates="account", cascade="all, delete-orphan"
    )
    oauth_connection: Mapped["OAuthConnection | None"] = relationship(
        "OAuthConnection", back_populates="account", uselist=False, cascade="all, delete-orphan"
    )
    sync_logs: Mapped[list["EmailSyncLog"]] = relationship(
        "EmailSyncLog", back_populates="account", cascade="all, delete-orphan"
    )
    synced_emails: Mapped[list["SyncedEmail"]] = relationship(
        "SyncedEmail", back_populates="account", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_accounts_type_status", "account_type", "status"),
    )


class AccountLabel(Base):
    """Purpose/group labels attached to an account."""

    __tablename__ = "account_labels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    account: Mapped["Account"] = relationship("Account", back_populates="labels")

    __table_args__ = (
        UniqueConstraint("account_id", "name", name="uq_account_label_name"),
    )
