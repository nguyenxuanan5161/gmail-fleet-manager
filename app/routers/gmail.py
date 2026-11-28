"""Gmail OAuth 2.0 and Email Management API endpoints (Module B)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.oauth import OAuthConnection, OAuthStatus
from app.schemas.gmail import (
    EmailSyncRequest,
    EmailSyncResult,
    OAuthAuthorizeResponse,
    OAuthConnectRequest,
    OAuthStatusResponse,
    SyncedEmailResponse,
)
from app.security.permissions import Principal, Role, record_audit_log, require_role
from app.services.account_service import AccountService
from app.services.gmail_service import GmailService

router = APIRouter(prefix="/api/v1/gmail", tags=["Gmail"])


def get_gmail_service() -> GmailService:
    return GmailService()


@router.get("/accounts/{account_id}/oauth/authorize", response_model=OAuthAuthorizeResponse)
def get_oauth_authorization_url(
    account_id: int,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    url, scopes = GmailService.build_authorization_url(account_id)
    return OAuthAuthorizeResponse(account_id=account_id, authorization_url=url, scopes=scopes)


@router.post("/accounts/{account_id}/oauth/connect", response_model=OAuthStatusResponse)
def connect_oauth(
    account_id: int,
    payload: OAuthConnectRequest,
    db: Session = Depends(get_db),
    service: GmailService = Depends(get_gmail_service),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    conn = service.save_oauth_connection(db, account, payload)
    record_audit_log(
        db,
        principal=principal,
        action="gmail.oauth_connect",
        target_type="account",
        target_id=str(account_id),
        details={"scopes": payload.scopes},
    )
    return OAuthStatusResponse(
        account_id=account.id,
        email=account.email,
        connected=conn.status == OAuthStatus.CONNECTED.value,
        status=conn.status,
        scopes=[s for s in conn.scopes.split(" ") if s],
        token_expires_at=conn.token_expires_at,
        last_refreshed_at=conn.last_refreshed_at,
    )


@router.get("/accounts/{account_id}/oauth/status", response_model=OAuthStatusResponse)
def get_oauth_status(
    account_id: int,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.VIEWER)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    conn = db.query(OAuthConnection).filter(OAuthConnection.account_id == account.id).first()
    if not conn:
        return OAuthStatusResponse(
            account_id=account.id,
            email=account.email,
            connected=False,
            status="disconnected",
            scopes=[],
            token_expires_at=None,
            last_refreshed_at=None,
        )

    return OAuthStatusResponse(
        account_id=account.id,
        email=account.email,
        connected=conn.status == OAuthStatus.CONNECTED.value,
        status=conn.status,
        scopes=[s for s in conn.scopes.split(" ") if s],
        token_expires_at=conn.token_expires_at,
        last_refreshed_at=conn.last_refreshed_at,
    )


@router.delete("/accounts/{account_id}/oauth", status_code=status.HTTP_204_NO_CONTENT)
def revoke_oauth(
    account_id: int,
    db: Session = Depends(get_db),
    service: GmailService = Depends(get_gmail_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    service.revoke_oauth_connection(db, account)
    record_audit_log(
        db,
        principal=principal,
        action="gmail.oauth_revoke",
        target_type="account",
        target_id=str(account_id),
    )


@router.post("/accounts/{account_id}/sync", response_model=EmailSyncResult)
def sync_account_emails(
    account_id: int,
    payload: EmailSyncRequest | None = None,
    db: Session = Depends(get_db),
    service: GmailService = Depends(get_gmail_service),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    req = payload or EmailSyncRequest()
    sync_log, emails = service.sync_mailbox(
        db, account, query=req.query, max_results=req.max_results
    )
    record_audit_log(
        db,
        principal=principal,
        action="gmail.sync",
        target_type="account",
        target_id=str(account_id),
        status_value=sync_log.status,
        details={"messages_fetched": sync_log.messages_fetched, "error_category": sync_log.error_category},
    )
    return EmailSyncResult(
        account_id=account.id,
        email=account.email,
        status=sync_log.status,
        messages_fetched=sync_log.messages_fetched,
        error_category=sync_log.error_category,
        error_detail=sync_log.error_detail,
        emails=[
            SyncedEmailResponse(
                id=e.id,
                account_id=e.account_id,
                account=account.email,
                gmail_message_id=e.gmail_message_id,
                sender=e.sender,
                subject=e.subject,
                snippet=e.snippet,
                category=e.category,
                verification_code=e.verification_code,
                received_at=e.received_at,
            )
            for e in emails
        ],
    )


@router.get("/messages", response_model=list[SyncedEmailResponse])
def search_messages(
    account_id: int | None = Query(default=None),
    sender: str | None = Query(default=None),
    subject: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.VIEWER)),
):
    emails = GmailService.search_synced_emails(
        db,
        account_id=account_id,
        sender=sender,
        subject=subject,
        category=category,
        limit=limit,
    )
    return [
        SyncedEmailResponse(
            id=e.id,
            account_id=e.account_id,
            account=e.account.email if e.account else "",
            gmail_message_id=e.gmail_message_id,
            sender=e.sender,
            subject=e.subject,
            snippet=e.snippet,
            category=e.category,
            verification_code=e.verification_code,
            received_at=e.received_at,
        )
        for e in emails
    ]
