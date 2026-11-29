"""Gmail API integration service with OAuth 2.0 and verification code extraction (Module B)."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re
from typing import Protocol
from urllib.parse import urlencode
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.account import Account, AccountStatus
from app.models.audit import EmailSyncLog, SyncedEmail
from app.models.oauth import OAuthConnection, OAuthStatus
from app.schemas.gmail import OAuthConnectRequest
from app.security.encryption import SecretManager, get_secret_manager

# Least-privilege Gmail scope by default
DEFAULT_GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

VERIFICATION_KEYWORDS = (
    "verification",
    "verify",
    "otp",
    "one-time",
    "security code",
    "confirmation code",
    "xác minh",
    "xác thực",
    "mã xác nhận",
    "mã xác thực",
    "mã bảo mật",
    "mã đăng nhập",
)

CODE_PATTERNS = (
    re.compile(r"(?:code|otp|pin|mã)\s*(?:is|:|#)?\s*([0-9]{4,8})\b", re.IGNORECASE),
    re.compile(r"\b([0-9]{6})\b"),
)


class GmailAuthError(Exception):
    """Raised when OAuth token is revoked, expired, or lacks required scope."""


class GmailNetworkError(Exception):
    """Raised on transient network/HTTP 5xx/timeout errors."""


class GmailRateLimitError(Exception):
    """Raised when Gmail API quota / rate limit is hit."""


@dataclass
class RawGmailMessage:
    message_id: str
    thread_id: str | None
    sender: str
    subject: str
    snippet: str
    received_at: datetime
    recipient: str | None = None


class GmailClientProtocol(Protocol):
    """Protocol allowing real Google Gmail API client or test doubles."""

    def list_messages(
        self,
        *,
        access_token: str,
        refresh_token: str | None,
        scopes: list[str],
        query: str | None = None,
        max_results: int = 20,
    ) -> list[RawGmailMessage]: ...


class GoogleGmailApiClient:
    """Production Gmail API client using google-api-python-client + OAuth 2.0."""

    def list_messages(
        self,
        *,
        access_token: str,
        refresh_token: str | None,
        scopes: list[str],
        query: str | None = None,
        max_results: int = 20,
    ) -> list[RawGmailMessage]:
        from google.auth.exceptions import RefreshError
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError

        settings = get_settings()
        creds = Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.google_client_id or None,
            client_secret=settings.google_client_secret or None,
            scopes=scopes,
        )

        try:
            service = build("gmail", "v1", credentials=creds, cache_discovery=False)
            list_resp = (
                service.users()
                .messages()
                .list(userId="me", q=query or "", maxResults=max_results)
                .execute()
            )
            message_refs = list_resp.get("messages", [])
            results: list[RawGmailMessage] = []

            for ref in message_refs:
                msg = (
                    service.users()
                    .messages()
                    .get(
                        userId="me",
                        id=ref["id"],
                        format="metadata",
                        metadataHeaders=["From", "To", "Delivered-To", "X-Forwarded-To", "Subject", "Date"],
                    )
                    .execute()
                )
                headers = {
                    h["name"].lower(): h["value"]
                    for h in msg.get("payload", {}).get("headers", [])
                }
                raw_date = headers.get("date")
                try:
                    received_at = parsedate_to_datetime(raw_date) if raw_date else datetime.now(timezone.utc)
                except (TypeError, ValueError):
                    received_at = datetime.now(timezone.utc)

                recipient_parts = list(
                    dict.fromkeys(
                        v.strip()
                        for v in (
                            headers.get("to"),
                            headers.get("delivered-to"),
                            headers.get("x-forwarded-to"),
                        )
                        if v and v.strip()
                    )
                )
                recipient_val = ", ".join(recipient_parts)[:320] if recipient_parts else None

                results.append(
                    RawGmailMessage(
                        message_id=msg["id"],
                        thread_id=msg.get("threadId"),
                        sender=headers.get("from", "unknown"),
                        recipient=recipient_val,
                        subject=headers.get("subject", ""),
                        snippet=msg.get("snippet", ""),
                        received_at=received_at,
                    )
                )
            return results
        except RefreshError as exc:
            raise GmailAuthError(f"OAuth token refresh failed: {exc}") from exc
        except HttpError as exc:
            status_code = getattr(exc.resp, "status", None)
            if status_code in (401, 403):
                raise GmailAuthError(f"Gmail API authorization error ({status_code}): {exc}") from exc
            if status_code == 429:
                raise GmailRateLimitError(f"Gmail API rate limit exceeded: {exc}") from exc
            raise GmailNetworkError(f"Gmail API HTTP error ({status_code}): {exc}") from exc
        except OSError as exc:
            raise GmailNetworkError(f"Network error contacting Gmail API: {exc}") from exc


def classify_email(subject: str, snippet: str) -> tuple[str, str | None]:
    """Classify an authorized email and extract verification codes when applicable."""
    combined = f"{subject} {snippet}".strip()
    lowered = combined.lower()

    is_verification = any(kw in lowered for kw in VERIFICATION_KEYWORDS)
    if is_verification:
        for pattern in CODE_PATTERNS:
            match = pattern.search(combined)
            if match:
                return "verification", match.group(1)
        return "verification", None

    if any(kw in lowered for kw in ("security alert", "new sign-in", "password", "2-step")):
        return "security_alert", None
    if any(kw in lowered for kw in ("invoice", "receipt", "billing", "payment")):
        return "billing", None
    return "general", None


class GmailService:
    """Manages OAuth 2.0 connections and authorized mailbox sync."""

    def __init__(
        self,
        *,
        secret_manager: SecretManager | None = None,
        client: GmailClientProtocol | None = None,
    ) -> None:
        self.secret_manager = secret_manager or get_secret_manager()
        self.client = client or GoogleGmailApiClient()

    @staticmethod
    def build_authorization_url(
        account_id: int,
        scopes: list[str] | None = None,
        login_hint: str | None = None,
    ) -> tuple[str, list[str]]:
        settings = get_settings()
        target_scopes = scopes or DEFAULT_GMAIL_SCOPES
        params = {
            "client_id": settings.google_client_id or "CONFIGURE_GOOGLE_CLIENT_ID",
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": " ".join(target_scopes),
            "access_type": "offline",
            "prompt": "consent",
            "state": f"account:{account_id}",
        }
        if login_hint:
            params["login_hint"] = login_hint
        url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
        return url, target_scopes

    def save_oauth_connection(
        self,
        db: Session,
        account: Account,
        payload: OAuthConnectRequest,
    ) -> OAuthConnection:
        """Encrypt and persist OAuth 2.0 tokens for an account."""
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=payload.expires_in_seconds)
        scopes_str = " ".join(payload.scopes)

        encrypted_access = self.secret_manager.encrypt(payload.access_token)
        encrypted_refresh = (
            self.secret_manager.encrypt(payload.refresh_token)
            if payload.refresh_token
            else None
        )

        conn = db.query(OAuthConnection).filter(OAuthConnection.account_id == account.id).first()
        if conn:
            conn.status = OAuthStatus.CONNECTED.value
            conn.scopes = scopes_str
            conn.encrypted_access_token = encrypted_access
            if encrypted_refresh is not None:
                conn.encrypted_refresh_token = encrypted_refresh
            conn.token_expires_at = expires_at
            conn.last_refreshed_at = now
        else:
            conn = OAuthConnection(
                account_id=account.id,
                provider="google",
                status=OAuthStatus.CONNECTED.value,
                scopes=scopes_str,
                encrypted_access_token=encrypted_access,
                encrypted_refresh_token=encrypted_refresh,
                token_expires_at=expires_at,
                last_refreshed_at=now,
            )
            db.add(conn)

        account.status = AccountStatus.ACTIVE.value
        account.last_error_category = None
        account.last_error_message = None
        account.last_health_check_at = now

        db.commit()
        db.refresh(conn)
        return conn

    def revoke_oauth_connection(self, db: Session, account: Account) -> None:
        conn = db.query(OAuthConnection).filter(OAuthConnection.account_id == account.id).first()
        if conn:
            conn.status = OAuthStatus.REVOKED.value
            conn.encrypted_access_token = ""
            conn.encrypted_refresh_token = None
        account.status = AccountStatus.REAUTH_REQUIRED.value
        db.commit()

    def sync_mailbox(
        self,
        db: Session,
        account: Account,
        *,
        query: str | None = None,
        max_results: int = 20,
    ) -> tuple[EmailSyncLog, list[SyncedEmail]]:
        """Sync authorized emails and distinguish auth errors from network/quota errors."""
        now = datetime.now(timezone.utc)
        sync_log = EmailSyncLog(account_id=account.id, status="running", messages_fetched=0, started_at=now)
        db.add(sync_log)
        db.flush()

        conn = db.query(OAuthConnection).filter(OAuthConnection.account_id == account.id).first()
        if not conn or conn.status != OAuthStatus.CONNECTED.value or not conn.encrypted_access_token:
            sync_log.status = "auth_error"
            sync_log.error_category = "auth_error"
            sync_log.error_detail = "No active OAuth 2.0 connection for this account"
            sync_log.completed_at = datetime.now(timezone.utc)
            account.status = AccountStatus.REAUTH_REQUIRED.value
            account.last_error_category = "auth_error"
            account.last_error_message = sync_log.error_detail
            account.last_health_check_at = sync_log.completed_at
            db.commit()
            return sync_log, []

        access_token = self.secret_manager.decrypt(conn.encrypted_access_token)
        refresh_token = (
            self.secret_manager.decrypt(conn.encrypted_refresh_token)
            if conn.encrypted_refresh_token
            else None
        )
        scopes = [s for s in conn.scopes.split(" ") if s] or DEFAULT_GMAIL_SCOPES

        try:
            raw_messages = self.client.list_messages(
                access_token=access_token,
                refresh_token=refresh_token,
                scopes=scopes,
                query=query,
                max_results=max_results,
            )
        except GmailAuthError as exc:
            # Token revoked/expired -> mark reauthorization required, NOT suspended
            conn.status = OAuthStatus.REAUTH_REQUIRED.value
            account.status = AccountStatus.REAUTH_REQUIRED.value
            account.last_error_category = "auth_error"
            account.last_error_message = str(exc)
            account.last_health_check_at = datetime.now(timezone.utc)
            sync_log.status = "auth_error"
            sync_log.error_category = "auth_error"
            sync_log.error_detail = str(exc)
            sync_log.completed_at = datetime.now(timezone.utc)
            db.commit()
            return sync_log, []
        except GmailRateLimitError as exc:
            # Quota error -> do NOT mark account as suspended or locked
            account.last_error_category = "rate_limit"
            account.last_error_message = str(exc)
            account.last_health_check_at = datetime.now(timezone.utc)
            sync_log.status = "rate_limited"
            sync_log.error_category = "rate_limit"
            sync_log.error_detail = str(exc)
            sync_log.completed_at = datetime.now(timezone.utc)
            db.commit()
            return sync_log, []
        except GmailNetworkError as exc:
            # Transient network failure -> preserve account status
            account.last_error_category = "network_error"
            account.last_error_message = str(exc)
            account.last_health_check_at = datetime.now(timezone.utc)
            sync_log.status = "network_error"
            sync_log.error_category = "network_error"
            sync_log.error_detail = str(exc)
            sync_log.completed_at = datetime.now(timezone.utc)
            db.commit()
            return sync_log, []

        stored: list[SyncedEmail] = []
        for raw in raw_messages:
            category, code = classify_email(raw.subject, raw.snippet)
            existing = (
                db.query(SyncedEmail)
                .filter(
                    SyncedEmail.account_id == account.id,
                    SyncedEmail.gmail_message_id == raw.message_id,
                )
                .first()
            )
            if existing:
                existing.category = category
                existing.verification_code = code
                if raw.recipient:
                    existing.recipient = raw.recipient
                stored.append(existing)
                continue

            record = SyncedEmail(
                account_id=account.id,
                gmail_message_id=raw.message_id,
                thread_id=raw.thread_id,
                sender=raw.sender,
                recipient=raw.recipient,
                subject=raw.subject,
                snippet=raw.snippet,
                category=category,
                verification_code=code,
                received_at=raw.received_at,
            )
            db.add(record)
            stored.append(record)

        finished_at = datetime.now(timezone.utc)
        sync_log.status = "success"
        sync_log.messages_fetched = len(stored)
        sync_log.completed_at = finished_at

        account.status = AccountStatus.ACTIVE.value
        account.last_error_category = None
        account.last_error_message = None
        account.last_health_check_at = finished_at

        db.commit()
        for item in stored:
            db.refresh(item)
        return sync_log, stored

    @staticmethod
    def search_synced_emails(
        db: Session,
        *,
        account_id: int | None = None,
        sender: str | None = None,
        subject: str | None = None,
        category: str | None = None,
        limit: int = 50,
    ) -> list[SyncedEmail]:
        query = db.query(SyncedEmail)
        if account_id is not None:
            query = query.filter(SyncedEmail.account_id == account_id)
        if sender:
            query = query.filter(SyncedEmail.sender.ilike(f"%{sender.strip()}%"))
        if subject:
            query = query.filter(SyncedEmail.subject.ilike(f"%{subject.strip()}%"))
        if category:
            query = query.filter(SyncedEmail.category == category.strip().lower())
        return query.order_by(SyncedEmail.received_at.desc()).limit(limit).all()
