"""Background synchronization service with Celery + Redis integration."""

from celery import Celery
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.connection import SessionLocal
from app.models.account import Account
from app.models.oauth import OAuthConnection, OAuthStatus
from app.services.gmail_service import GmailService

settings = get_settings()

celery_app = Celery(
    "gmail_fleet_manager",
    broker=settings.redis_url,
    backend=settings.redis_url,
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
)


def sync_all_connected_accounts(
    db: Session,
    *,
    gmail_service: GmailService | None = None,
    max_results: int = 20,
) -> dict[str, int]:
    """Synchronize all accounts that currently have an active OAuth connection."""
    service = gmail_service or GmailService()
    connected_accounts = (
        db.query(Account)
        .join(OAuthConnection, OAuthConnection.account_id == Account.id)
        .filter(OAuthConnection.status == OAuthStatus.CONNECTED.value)
        .all()
    )

    summary = {"total": len(connected_accounts), "success": 0, "failed": 0, "messages": 0}
    for account in connected_accounts:
        log, _ = service.sync_mailbox(db, account, max_results=max_results)
        if log.status == "success":
            summary["success"] += 1
            summary["messages"] += log.messages_fetched
        else:
            summary["failed"] += 1
    return summary


@celery_app.task(name="gmail_fleet.sync_account")
def sync_account_task(account_id: int, max_results: int = 20) -> dict[str, int | str]:
    """Celery background task to sync a single authorized mailbox."""
    db = SessionLocal()
    try:
        account = db.query(Account).filter(Account.id == account_id).first()
        if not account:
            return {"status": "not_found", "account_id": account_id}
        log, _ = GmailService().sync_mailbox(db, account, max_results=max_results)
        return {
            "account_id": account_id,
            "status": log.status,
            "messages_fetched": log.messages_fetched,
        }
    finally:
        db.close()


@celery_app.task(name="gmail_fleet.sync_fleet")
def sync_fleet_task(max_results: int = 20) -> dict[str, int]:
    """Celery background task to sync all connected mailboxes."""
    db = SessionLocal()
    try:
        return sync_all_connected_accounts(db, max_results=max_results)
    finally:
        db.close()
