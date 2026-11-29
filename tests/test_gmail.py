"""Tests for Gmail API OAuth 2.0, encrypted tokens, email sync, and error handling (Module B)."""

from datetime import datetime, timezone

from app.main import app
from app.models.oauth import OAuthConnection
from app.routers.gmail import get_gmail_service
from app.services.gmail_service import (
    GmailAuthError,
    GmailNetworkError,
    GmailService,
    RawGmailMessage,
)


class FakeGmailClient:
    def __init__(self, messages=None, error=None):
        self.messages = messages or []
        self.error = error

    def list_messages(self, *, access_token, refresh_token, scopes, query=None, max_results=20):
        if self.error:
            raise self.error
        return self.messages


def test_oauth_encryption_and_verification_code_sync(client, db_session, operator_headers):
    acc = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "oauth01@gmail.com", "account_type": "personal"},
    ).json()

    # Check authorization URL generation
    auth_url_resp = client.get(
        f"/api/v1/gmail/accounts/{acc['id']}/oauth/authorize",
        headers=operator_headers,
    )
    assert auth_url_resp.status_code == 200
    assert "gmail.readonly" in auth_url_resp.json()["authorization_url"]

    # Connect OAuth tokens
    raw_access = "ya29.super-secret-access-token-12345"
    raw_refresh = "1//super-secret-refresh-token-67890"
    conn_resp = client.post(
        f"/api/v1/gmail/accounts/{acc['id']}/oauth/connect",
        headers=operator_headers,
        json={"access_token": raw_access, "refresh_token": raw_refresh},
    )
    assert conn_resp.status_code == 200
    assert conn_resp.json()["connected"] is True

    # Verify tokens are encrypted in DB (never stored in plaintext)
    stored_conn = db_session.query(OAuthConnection).filter_by(account_id=acc["id"]).first()
    assert stored_conn is not None
    assert raw_access not in stored_conn.encrypted_access_token
    assert raw_refresh not in (stored_conn.encrypted_refresh_token or "")

    # Sync with fake Gmail client returning a verification email
    fake_messages = [
        RawGmailMessage(
            message_id="msg-001",
            thread_id="thr-001",
            sender="service@example.com",
            subject="Email verification",
            snippet="Your verification code is 482910. Valid for 10 minutes.",
            received_at=datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc),
        ),
        RawGmailMessage(
            message_id="msg-002",
            thread_id="thr-002",
            sender="billing@example.com",
            subject="Monthly invoice #99",
            snippet="Your receipt is attached.",
            received_at=datetime(2026, 11, 28, 10, 5, 0, tzinfo=timezone.utc),
        ),
    ]
    app.dependency_overrides[get_gmail_service] = lambda: GmailService(
        client=FakeGmailClient(messages=fake_messages)
    )
    try:
        sync_resp = client.post(
            f"/api/v1/gmail/accounts/{acc['id']}/sync",
            headers=operator_headers,
            json={"max_results": 10},
        )
        assert sync_resp.status_code == 200
        body = sync_resp.json()
        assert body["status"] == "success"
        assert body["messages_fetched"] == 2

        verif = next(e for e in body["emails"] if e["gmail_message_id"] == "msg-001")
        assert verif["category"] == "verification"
        assert verif["verification_code"] == "482910"

        # Search synced messages by category
        search_resp = client.get(
            "/api/v1/gmail/messages",
            headers=operator_headers,
            params={"category": "verification"},
        )
        assert search_resp.status_code == 200
        assert len(search_resp.json()) == 1
    finally:
        app.dependency_overrides.pop(get_gmail_service, None)


def test_gmail_sync_distinguishes_auth_vs_network_errors(client, operator_headers):
    acc = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "errors01@gmail.com", "account_type": "personal"},
    ).json()
    client.post(
        f"/api/v1/gmail/accounts/{acc['id']}/oauth/connect",
        headers=operator_headers,
        json={"access_token": "ya29.valid-looking-token"},
    )

    # Network error -> account stays ACTIVE
    app.dependency_overrides[get_gmail_service] = lambda: GmailService(
        client=FakeGmailClient(error=GmailNetworkError("DNS timeout"))
    )
    try:
        res = client.post(f"/api/v1/gmail/accounts/{acc['id']}/sync", headers=operator_headers)
        assert res.json()["error_category"] == "network_error"
        acc_after_net = client.get(f"/api/v1/accounts/{acc['id']}", headers=operator_headers).json()
        assert acc_after_net["status"] == "active"
    finally:
        app.dependency_overrides.pop(get_gmail_service, None)

    # Auth error -> account becomes REAUTHORIZATION_REQUIRED (not suspended)
    app.dependency_overrides[get_gmail_service] = lambda: GmailService(
        client=FakeGmailClient(error=GmailAuthError("Token revoked"))
    )
    try:
        res = client.post(f"/api/v1/gmail/accounts/{acc['id']}/sync", headers=operator_headers)
        assert res.json()["error_category"] == "auth_error"
        acc_after_auth = client.get(f"/api/v1/accounts/{acc['id']}", headers=operator_headers).json()
        assert acc_after_auth["status"] == "reauthorization_required"
    finally:
        app.dependency_overrides.pop(get_gmail_service, None)


def test_otp_fetch_and_bulk_sync(client, operator_headers):
    acc1 = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "vbee01@gmail.com", "account_type": "personal"},
    ).json()
    acc2 = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "vbee02@gmail.com", "account_type": "personal"},
    ).json()

    for acc in (acc1, acc2):
        client.post(
            f"/api/v1/gmail/accounts/{acc['id']}/oauth/connect",
            headers=operator_headers,
            json={"access_token": "ya29.valid-test-token-12345"},
        )

    now = datetime.now(timezone.utc)
    fake_messages = [
        RawGmailMessage(
            message_id="msg-vbee-1",
            thread_id="thr-vbee-1",
            sender="no-reply@vbee.vn",
            subject="Mã xác thực đăng nhập Vbee Pro",
            snippet="Mã xác thực của bạn là: 918273. Hiệu lực trong 5 phút.",
            received_at=now,
        ),
    ]
    app.dependency_overrides[get_gmail_service] = lambda: GmailService(
        client=FakeGmailClient(messages=fake_messages)
    )
    try:
        otp_resp = client.post(
            "/api/v1/gmail/otp/fetch",
            headers=operator_headers,
            json={"email": "vbee01@gmail.com", "sender": "vbee", "timeout_seconds": 0},
        )
        assert otp_resp.status_code == 200
        otp_body = otp_resp.json()
        assert otp_body["found"] is True
        assert otp_body["code"] == "918273"
        assert otp_body["status"] == "found"

        bulk_resp = client.post(
            "/api/v1/gmail/sync/bulk",
            headers=operator_headers,
            json={"max_results": 10},
        )
        assert bulk_resp.status_code == 200
        bulk_body = bulk_resp.json()
        assert bulk_body["total_accounts"] == 2
        assert bulk_body["succeeded"] == 2
        assert bulk_body["failed"] == 0
        assert all(r["latest_verification_code"] == "918273" for r in bulk_body["results"])
    finally:
        app.dependency_overrides.pop(get_gmail_service, None)


def test_otp_fetch_filters_by_to_email_for_forwarded_inboxes(client, operator_headers):
    master = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "master@gmail.com", "account_type": "personal"},
    ).json()
    client.post(
        f"/api/v1/gmail/accounts/{master['id']}/oauth/connect",
        headers=operator_headers,
        json={"access_token": "ya29.valid-master-token-99999"},
    )

    now = datetime.now(timezone.utc)
    forwarded_messages = [
        RawGmailMessage(
            message_id="msg-fwd-1",
            thread_id="thr-fwd-1",
            sender="no-reply@vbee.vn",
            recipient="mail1@gmail.com",
            subject="Mã xác thực Vbee Pro",
            snippet="Mã xác thực của bạn là 111222.",
            received_at=now,
        ),
        RawGmailMessage(
            message_id="msg-fwd-2",
            thread_id="thr-fwd-2",
            sender="no-reply@vbee.vn",
            recipient="mail2@gmail.com",
            subject="Mã xác thực Vbee Pro",
            snippet="Mã xác thực của bạn là 333444.",
            received_at=now,
        ),
    ]
    app.dependency_overrides[get_gmail_service] = lambda: GmailService(
        client=FakeGmailClient(messages=forwarded_messages)
    )
    try:
        r1 = client.post(
            "/api/v1/gmail/otp/fetch",
            headers=operator_headers,
            json={
                "email": "master@gmail.com",
                "to_email": "mail1@gmail.com",
                "sender": "vbee",
                "timeout_seconds": 0,
            },
        ).json()
        assert r1["found"] is True
        assert r1["code"] == "111222"
        assert r1["to_email"] == "mail1@gmail.com"

        r2 = client.post(
            "/api/v1/gmail/otp/fetch",
            headers=operator_headers,
            json={
                "email": "master@gmail.com",
                "to_email": "mail2@gmail.com",
                "sender": "vbee",
                "timeout_seconds": 0,
            },
        ).json()
        assert r2["found"] is True
        assert r2["code"] == "333444"
        assert r2["to_email"] == "mail2@gmail.com"
    finally:
        app.dependency_overrides.pop(get_gmail_service, None)

