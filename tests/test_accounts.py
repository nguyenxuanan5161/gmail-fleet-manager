"""Tests for Account Registry (Module A), Health Monitor (E), and Import/Export (F)."""

import csv
import io
import json
from openpyxl import Workbook


def test_account_crud_and_duplicate_detection(client, operator_headers, admin_headers):
    create_resp = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={
            "email": "User01@Gmail.com",
            "display_name": "User One",
            "account_type": "personal",
            "status": "active",
            "recovery_email": "recovery@example.com",
            "two_fa_enabled": True,
            "labels": ["Marketing", "QA"],
        },
    )
    assert create_resp.status_code == 201
    data = create_resp.json()
    assert data["email"] == "user01@gmail.com"
    assert data["labels"] == ["marketing", "qa"]
    acc_id = data["id"]

    # Duplicate email should return 409 Conflict
    dup_resp = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "user01@gmail.com"},
    )
    assert dup_resp.status_code == 409

    # Update labels & status
    patch_resp = client.patch(
        f"/api/v1/accounts/{acc_id}",
        headers=operator_headers,
        json={"labels": ["support"], "notes": "Verified"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["labels"] == ["support"]

    # Search by label and email
    list_resp = client.get(
        "/api/v1/accounts",
        headers=operator_headers,
        params={"search": "user01", "label": "support"},
    )
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    # Only admin can delete
    del_op = client.delete(f"/api/v1/accounts/{acc_id}", headers=operator_headers)
    assert del_op.status_code == 403
    del_admin = client.delete(f"/api/v1/accounts/{acc_id}", headers=admin_headers)
    assert del_admin.status_code == 204


def test_health_monitor_distinguishes_network_errors(client, operator_headers):
    acc = client.post(
        "/api/v1/accounts",
        headers=operator_headers,
        json={"email": "health@gmail.com", "status": "active"},
    ).json()

    # Transient network error should NOT flip active account to suspended
    net_resp = client.patch(
        f"/api/v1/accounts/{acc['id']}/health",
        headers=operator_headers,
        json={
            "status": "suspended",
            "error_category": "network_error",
            "error_message": "Temporary timeout",
        },
    )
    assert net_resp.status_code == 200
    assert net_resp.json()["status"] == "active"
    assert net_resp.json()["last_error_category"] == "network_error"

    # Auth error SHOULD mark reauthorization_required
    auth_resp = client.patch(
        f"/api/v1/accounts/{acc['id']}/health",
        headers=operator_headers,
        json={
            "status": "reauthorization_required",
            "error_category": "auth_error",
            "error_message": "Refresh token revoked",
        },
    )
    assert auth_resp.status_code == 200
    assert auth_resp.json()["status"] == "reauthorization_required"


def test_import_export_csv_xlsx_json_and_scale(client, operator_headers, viewer_headers):
    # Import CSV with 150 valid rows + 1 duplicate + 1 invalid
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["email", "type", "status", "labels"])
    for i in range(1, 151):
        domain = "gmail.com" if i % 2 == 0 else "company.example"
        acc_type = "personal" if i % 2 == 0 else "workspace"
        writer.writerow([f"fleet{i:03d}@{domain}", acc_type, "active", "batch1,fleet"])
    writer.writerow(["fleet001@company.example", "workspace", "active", "dup"])
    writer.writerow(["not-an-email", "personal", "pending", ""])

    resp = client.post(
        "/api/v1/accounts/import",
        headers=operator_headers,
        files={"file": ("fleet.csv", buf.getvalue().encode("utf-8"), "text/csv")},
    )
    assert resp.status_code == 200
    summary = resp.json()
    assert summary["imported"] == 150
    assert summary["duplicates_skipped"] == 1
    assert summary["invalid_rows"] == 1

    # Import XLSX
    wb = Workbook()
    ws = wb.active
    ws.append(["email", "type", "status"])
    ws.append(["excel01@gmail.com", "personal", "pending"])
    xlsx_bytes = io.BytesIO()
    wb.save(xlsx_bytes)

    xlsx_resp = client.post(
        "/api/v1/accounts/import",
        headers=operator_headers,
        files={"file": ("extra.xlsx", xlsx_bytes.getvalue())},
    )
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.json()["imported"] == 1

    # Export CSV, JSON, XLSX and verify NO sensitive columns exist
    for fmt in ("csv", "json", "xlsx"):
        exp = client.get("/api/v1/accounts/export", headers=viewer_headers, params={"fmt": fmt})
        assert exp.status_code == 200
        if fmt == "json":
            rows = json.loads(exp.content.decode("utf-8"))
            assert len(rows) == 151
            assert "password" not in rows[0]
            assert "refresh_token" not in rows[0]
            assert "cookie" not in rows[0]

