"""Pydantic schemas for Fleet Analytics (Module G) and Audit Logs."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict


class FleetAnalyticsResponse(BaseModel):
    total_accounts: int
    personal_accounts: int
    workspace_accounts: int
    active_accounts: int
    pending_accounts: int
    reauthorization_required_accounts: int
    suspended_accounts: int
    unknown_accounts: int
    oauth_connected_accounts: int
    two_fa_enabled_accounts: int
    total_synced_emails: int
    verification_emails_count: int
    sync_runs_total: int
    sync_runs_failed: int


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    actor_role: str
    action: str
    target_type: str
    target_id: str | None
    status: str
    details: str | None
    created_at: datetime
