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

