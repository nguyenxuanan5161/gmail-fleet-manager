"""Tests for Security (Module D), RBAC, Audit Logs, and Analytics (Module G)."""

import pytest

from app.security.encryption import SecretManager


def test_secret_manager_roundtrip_and_invalid_key():
    sm1 = SecretManager("custom-key-one")
    sm2 = SecretManager("custom-key-two")

    cipher = sm1.encrypt("my-oauth-refresh-token")
    assert cipher != "my-oauth-refresh-token"
    assert sm1.decrypt(cipher) == "my-oauth-refresh-token"

    with pytest.raises(ValueError):
        sm2.decrypt(cipher)

    assert SecretManager.mask("ya29.1234567890abcd") == "ya29...abcd"


def test_rbac_audit_logs_and_analytics(client, admin_headers, operator_headers, viewer_headers):
    # Unauthenticated request rejected
    assert client.get("/api/v1/accounts").status_code == 401

    # Viewer cannot create accounts or view admin audit logs
    assert (
        client.post(
            "/api/v1/accounts",
            headers=viewer_headers,
            json={"email": "blocked@gmail.com"},
        ).status_code
        == 403
    )
    assert client.get("/api/v1/audit/logs", headers=viewer_headers).status_code == 403

    # Operator creates two accounts
    client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "a1@gmail.com", "account_type": "personal", "status": "active", "two_fa_enabled": True},
    )
    client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "w1@corp.io", "account_type": "workspace", "status": "pending"},
    )

    # Analytics overview reflects both accounts
    stats = client.get("/api/v1/analytics/overview", headers=viewer_headers).json()
    assert stats["total_accounts"] == 2
    assert stats["personal_accounts"] == 1
    assert stats["workspace_accounts"] == 1
    assert stats["active_accounts"] == 1
    assert stats["pending_accounts"] == 1
    assert stats["two_fa_enabled_accounts"] == 1

    # Admin can inspect audit logs
    logs = client.get("/api/v1/audit/logs", headers=admin_headers).json()
    assert len(logs) >= 2
    assert all(log["action"] == "account.create" for log in logs[:2])

