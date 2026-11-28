"""Pydantic schemas for Account Registry, Health Monitor, and Import/Export."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.account import AccountStatus, AccountType


class AccountBase(BaseModel):
    email: str = Field(..., min_length=5, max_length=320)
    display_name: str | None = Field(default=None, max_length=255)
    account_type: AccountType = AccountType.PERSONAL
    status: AccountStatus = AccountStatus.PENDING
    recovery_email: str | None = Field(default=None, max_length=320)
    two_fa_enabled: bool = False
    workspace_domain: str | None = Field(default=None, max_length=255)
    notes: str | None = None

    @field_validator("email", "recovery_email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Invalid email format")
        return cleaned


class AccountCreate(AccountBase):
    labels: list[str] = Field(default_factory=list)


class AccountUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=255)
    account_type: AccountType | None = None
    status: AccountStatus | None = None
    recovery_email: str | None = Field(default=None, max_length=320)
    two_fa_enabled: bool | None = None
    workspace_domain: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    labels: list[str] | None = None


class AccountHealthUpdate(BaseModel):
    status: AccountStatus
    error_category: str | None = Field(
        default=None,
        description="Distinguish 'auth_error', 'network_error', 'rate_limit', 'account_state'",
    )
    error_message: str | None = None


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    display_name: str | None
    account_type: str
    status: str
    recovery_email: str | None
    two_fa_enabled: bool
    workspace_domain: str | None
    workspace_external_id: str | None
    notes: str | None
    labels: list[str] = Field(default_factory=list)
    oauth_connected: bool = False
    last_health_check_at: datetime | None
    last_error_category: str | None
    last_error_message: str | None
    created_at: datetime
    updated_at: datetime


class AccountListResponse(BaseModel):
    total: int
    items: list[AccountResponse]


class ImportSummary(BaseModel):
    imported: int
    duplicates_skipped: int
    invalid_rows: int
    errors: list[str] = Field(default_factory=list)
