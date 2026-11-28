"""Analytics Dashboard API endpoints (Module G)."""

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.account import Account, AccountStatus, AccountType
from app.models.audit import EmailSyncLog, SyncedEmail
from app.models.oauth import OAuthConnection, OAuthStatus
from app.schemas.analytics import FleetAnalyticsResponse
from app.security.permissions import Principal, Role, require_role

router = APIRouter(prefix="/api/v1/analytics", tags=["Analytics"])


@router.get("/overview", response_model=FleetAnalyticsResponse)
def get_fleet_overview(
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.VIEWER)),
):
    total_accounts = db.query(func.count(Account.id)).scalar() or 0

    type_counts = dict(
        db.query(Account.account_type, func.count(Account.id))
        .group_by(Account.account_type)
        .all()
    )
    status_counts = dict(
        db.query(Account.status, func.count(Account.id))
        .group_by(Account.status)
        .all()
    )

    oauth_connected = (
        db.query(func.count(OAuthConnection.id))
        .filter(OAuthConnection.status == OAuthStatus.CONNECTED.value)
        .scalar()
        or 0
    )
    two_fa_enabled = (
        db.query(func.count(Account.id))
        .filter(Account.two_fa_enabled.is_(True))
        .scalar()
        or 0
    )
    total_synced_emails = db.query(func.count(SyncedEmail.id)).scalar() or 0
    verification_emails = (
        db.query(func.count(SyncedEmail.id))
        .filter(SyncedEmail.category == "verification")
        .scalar()
        or 0
    )
    sync_runs_total = db.query(func.count(EmailSyncLog.id)).scalar() or 0
    sync_runs_failed = (
        db.query(func.count(EmailSyncLog.id))
        .filter(EmailSyncLog.status != "success")
        .scalar()
        or 0
    )

    return FleetAnalyticsResponse(
        total_accounts=total_accounts,
        personal_accounts=type_counts.get(AccountType.PERSONAL.value, 0),
        workspace_accounts=type_counts.get(AccountType.WORKSPACE.value, 0),
        active_accounts=status_counts.get(AccountStatus.ACTIVE.value, 0),
        pending_accounts=status_counts.get(AccountStatus.PENDING.value, 0),
        reauthorization_required_accounts=status_counts.get(AccountStatus.REAUTH_REQUIRED.value, 0),
        suspended_accounts=status_counts.get(AccountStatus.SUSPENDED.value, 0),
        unknown_accounts=status_counts.get(AccountStatus.UNKNOWN.value, 0),
        oauth_connected_accounts=oauth_connected,
        two_fa_enabled_accounts=two_fa_enabled,
        total_synced_emails=total_synced_emails,
        verification_emails_count=verification_emails,
        sync_runs_total=sync_runs_total,
        sync_runs_failed=sync_runs_failed,
    )
