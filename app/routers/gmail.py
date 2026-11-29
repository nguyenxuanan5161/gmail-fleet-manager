"""Gmail OAuth 2.0 and Email Management API endpoints (Module B)."""

from datetime import datetime, timedelta, timezone
import html
import time
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.connection import get_db
from app.models.account import Account
from app.models.oauth import OAuthConnection, OAuthStatus
from app.schemas.gmail import (
    BulkSyncItemResult,
    BulkSyncRequest,
    BulkSyncResponse,
    EmailSyncRequest,
    EmailSyncResult,
    OAuthAuthorizeResponse,
    OAuthConnectRequest,
    OAuthStatusResponse,
    OtpFetchRequest,
    OtpFetchResponse,
    SyncedEmailResponse,
)
from app.security.permissions import Principal, Role, record_audit_log, require_role
from app.services.account_service import AccountService
from app.services.gmail_service import DEFAULT_GMAIL_SCOPES, GmailService

router = APIRouter(prefix="/api/v1/gmail", tags=["Gmail"])


def get_gmail_service() -> GmailService:
    return GmailService()


def _oauth_html_page(title: str, message: str, *, success: bool = True) -> str:
    color = "#15803d" if success else "#b91c1c"
    bg = "#f0fdf4" if success else "#fef2f2"
    return (
        "<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:560px;margin:60px auto;padding:24px;}"
        f".card{{border:1px solid {color};background:{bg};border-radius:12px;padding:24px;}}"
        f"h2{{color:{color};margin-top:0;}}a{{color:#1d4ed8;}}</style></head><body>"
        f"<div class='card'><h2>{html.escape(title)}</h2><p>{html.escape(message)}</p>"
        "<p><a href='http://localhost:8501'>Quay lại Dashboard (http://localhost:8501)</a></p>"
        "</div></body></html>"
    )


@router.get("/oauth/callback", response_class=HTMLResponse)
def oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
    service: GmailService = Depends(get_gmail_service),
):
    """Receive Google OAuth 2.0 callback, exchange code for tokens, and persist encrypted credentials."""
    if error:
        return HTMLResponse(
            _oauth_html_page("Kết nối Google OAuth thất bại", f"Google trả về lỗi: {error}", success=False),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if not code or not state or not state.startswith("account:"):
        return HTMLResponse(
            _oauth_html_page("Thiếu tham số OAuth", "Đường dẫn callback thiếu mã xác thực (code) hoặc state hợp lệ.", success=False),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        account_id = int(state.split(":", 1)[1])
    except ValueError:
        return HTMLResponse(
            _oauth_html_page("State không hợp lệ", "Không xác định được ID tài khoản từ tham số state.", success=False),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    account = AccountService.get_account(db, account_id)
    if not account:
        return HTMLResponse(
            _oauth_html_page("Không tìm thấy tài khoản", f"Tài khoản ID {account_id} không tồn tại trong hệ thống.", success=False),
            status_code=status.HTTP_404_NOT_FOUND,
        )

    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        return HTMLResponse(
            _oauth_html_page(
                "Chưa cấu hình Google OAuth",
                "Vui lòng điền GOOGLE_CLIENT_ID và GOOGLE_CLIENT_SECRET vào tệp .env rồi khởi động lại backend.",
                success=False,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        token_resp = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=20.0,
        )
    except Exception as exc:
        return HTMLResponse(
            _oauth_html_page("Lỗi kết nối tới Google", f"Không thể đổi mã lấy token: {exc}", success=False),
            status_code=status.HTTP_502_BAD_GATEWAY,
        )

    if token_resp.status_code != 200:
        return HTMLResponse(
            _oauth_html_page("Google từ chối cấp token", f"Chi tiết ({token_resp.status_code}): {token_resp.text}", success=False),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    token_data = token_resp.json()
    access_token = token_data.get("access_token")
    if not access_token:
        return HTMLResponse(
            _oauth_html_page("Thiếu access_token", "Phản hồi từ Google không chứa access_token.", success=False),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    raw_scope = token_data.get("scope", "")
    scopes = [s for s in raw_scope.split(" ") if s] or DEFAULT_GMAIL_SCOPES
    payload = OAuthConnectRequest(
        access_token=access_token,
        refresh_token=token_data.get("refresh_token"),
        expires_in_seconds=int(token_data.get("expires_in", 3600)),
        scopes=scopes,
    )
    service.save_oauth_connection(db, account, payload)
    record_audit_log(
        db,
        principal=Principal(actor="oauth-callback", role=Role.OPERATOR),
        action="gmail.oauth_connect",
        target_type="account",
        target_id=str(account.id),
        details={"scopes": scopes, "via": "oauth_callback"},
    )
    return HTMLResponse(
        _oauth_html_page(
            "Kết nối Gmail thành công!",
            f"Tài khoản {account.email} đã được cấp quyền đọc Gmail. Bạn có thể quay lại Dashboard và bấm 'Đồng bộ thư & Lấy mã OTP ngay'.",
            success=True,
        )
    )


@router.get("/accounts/{account_id}/oauth/authorize", response_model=OAuthAuthorizeResponse)
def get_oauth_authorization_url(
    account_id: int,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    url, scopes = GmailService.build_authorization_url(account_id, login_hint=account.email)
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
                recipient=e.recipient,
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
            recipient=e.recipient,
            subject=e.subject,
            snippet=e.snippet,
            category=e.category,
            verification_code=e.verification_code,
            received_at=e.received_at,
        )
        for e in emails
    ]


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@router.post("/otp/fetch", response_model=OtpFetchResponse)
def fetch_latest_otp(
    payload: OtpFetchRequest,
    db: Session = Depends(get_db),
    service: GmailService = Depends(get_gmail_service),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    """Auto-poll a Gmail account by email until a fresh verification/OTP code arrives."""
    normalized_email = payload.email.strip().lower()
    account = db.query(Account).filter(Account.email == normalized_email).first()
    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy tài khoản email: {normalized_email}",
        )

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=payload.since_seconds)
    deadline = time.monotonic() + payload.timeout_seconds
    query_parts: list[str] = []
    if payload.sender and payload.sender.strip():
        query_parts.append(f"from:{payload.sender.strip()}")
    if payload.to_email and payload.to_email.strip():
        query_parts.append(f"to:{payload.to_email.strip()}")
    gmail_query = " ".join(query_parts) or None
    attempts = 0

    while True:
        attempts += 1
        sync_log, emails = service.sync_mailbox(
            db,
            account,
            query=gmail_query,
            max_results=payload.max_results,
        )

        if sync_log.status == "auth_error":
            return OtpFetchResponse(
                found=False,
                email=account.email,
                to_email=payload.to_email,
                attempts=attempts,
                status="auth_error",
                detail=sync_log.error_detail or "Tài khoản chưa kết nối OAuth 2.0 hoặc token đã hết hạn.",
            )

        candidates = sorted(emails, key=lambda e: _ensure_utc(e.received_at), reverse=True)
        for msg in candidates:
            if not msg.verification_code:
                continue
            if _ensure_utc(msg.received_at) < cutoff:
                continue
            if payload.to_email and payload.to_email.strip().lower() not in (msg.recipient or "").lower():
                continue
            if payload.sender and payload.sender.strip().lower() not in (msg.sender or "").lower():
                continue
            if payload.subject_contains and payload.subject_contains.strip().lower() not in (msg.subject or "").lower():
                continue

            record_audit_log(
                db,
                principal=principal,
                action="gmail.otp_fetch",
                target_type="account",
                target_id=str(account.id),
                status_value="success",
                details={"attempts": attempts, "sender": msg.sender, "to_email": payload.to_email},
            )
            return OtpFetchResponse(
                found=True,
                email=account.email,
                to_email=msg.recipient or payload.to_email,
                code=msg.verification_code,
                sender=msg.sender,
                subject=msg.subject,
                snippet=msg.snippet,
                received_at=msg.received_at,
                attempts=attempts,
                status="found",
            )

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(payload.poll_interval_seconds, remaining))

    return OtpFetchResponse(
        found=False,
        email=account.email,
        to_email=payload.to_email,
        attempts=attempts,
        status="timeout",
        detail="Hết thời gian chờ nhưng chưa tìm thấy mã OTP mới.",
    )


@router.post("/sync/bulk", response_model=BulkSyncResponse)
def bulk_sync_accounts(
    payload: BulkSyncRequest | None = None,
    db: Session = Depends(get_db),
    service: GmailService = Depends(get_gmail_service),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    """Sync multiple Gmail accounts in one call (defaults to all OAuth-connected accounts)."""
    req = payload or BulkSyncRequest()
    if req.account_ids:
        accounts = db.query(Account).filter(Account.id.in_(req.account_ids)).all()
    else:
        accounts = (
            db.query(Account)
            .join(OAuthConnection, OAuthConnection.account_id == Account.id)
            .filter(OAuthConnection.status == OAuthStatus.CONNECTED.value)
            .all()
        )

    results: list[BulkSyncItemResult] = []
    succeeded = 0
    failed = 0

    for acc in accounts:
        sync_log, emails = service.sync_mailbox(
            db,
            acc,
            query=req.query,
            max_results=req.max_results,
        )
        if sync_log.status == "success":
            succeeded += 1
        else:
            failed += 1

        otp_msgs = sorted(
            [e for e in emails if e.verification_code],
            key=lambda e: _ensure_utc(e.received_at),
            reverse=True,
        )
        results.append(
            BulkSyncItemResult(
                account_id=acc.id,
                email=acc.email,
                status=sync_log.status,
                messages_fetched=sync_log.messages_fetched,
                latest_verification_code=otp_msgs[0].verification_code if otp_msgs else None,
                error_detail=sync_log.error_detail,
            )
        )

    record_audit_log(
        db,
        principal=principal,
        action="gmail.sync_bulk",
        target_type="account_fleet",
        status_value="success" if failed == 0 else "partial",
        details={"total_accounts": len(accounts), "succeeded": succeeded, "failed": failed},
    )
    return BulkSyncResponse(
        total_accounts=len(accounts),
        succeeded=succeeded,
        failed=failed,
        results=results,
    )
