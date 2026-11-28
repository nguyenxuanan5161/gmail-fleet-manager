"""Streamlit MVP Dashboard for Gmail Fleet Manager."""

import os
import httpx
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
DEFAULT_API_KEY = os.getenv("ADMIN_API_KEY", "dev-admin-key")

st.set_page_config(page_title="Gmail Fleet Manager", layout="wide")
st.title("Gmail Fleet Manager")
st.caption("Centralized management for Personal Gmail (@gmail.com) & Google Workspace accounts")

with st.sidebar:
    st.header("Connection")
    api_url = st.text_input("Backend API URL", value=API_BASE_URL)
    api_key = st.text_input("API Key (X-API-Key)", value=DEFAULT_API_KEY, type="password")
    headers = {"X-API-Key": api_key}


def api_get(path: str, params: dict | None = None):
    resp = httpx.get(f"{api_url}{path}", headers=headers, params=params, timeout=15.0)
    resp.raise_for_status()
    return resp


def api_post(path: str, json_body: dict | None = None, files=None):
    resp = httpx.post(f"{api_url}{path}", headers=headers, json=json_body, files=files, timeout=20.0)
    resp.raise_for_status()
    return resp


tabs = st.tabs([
    "Analytics Overview",
    "Account Registry",
    "Import / Export",
    "Gmail Sync & Messages",
    "Workspace Provisioning",
    "Audit Logs",
])

# --- Tab 1: Analytics Overview (Module G) ---
with tabs[0]:
    st.subheader("Fleet Analytics")
    try:
        stats = api_get("/api/v1/analytics/overview").json()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total Accounts", stats["total_accounts"])
        c2.metric("Personal Gmail", stats["personal_accounts"])
        c3.metric("Google Workspace", stats["workspace_accounts"])
        c4.metric("Active Accounts", stats["active_accounts"])

        c5, c6, c7, c8 = st.columns(4)
        c5.metric("Pending", stats["pending_accounts"])
        c6.metric("Reauth Required", stats["reauthorization_required_accounts"])
        c7.metric("OAuth Connected", stats["oauth_connected_accounts"])
        c8.metric("Synced Emails", stats["total_synced_emails"])
    except Exception as exc:
        st.error(f"Could not load analytics from backend: {exc}")

# --- Tab 2: Account Registry (Module A & E) ---
with tabs[1]:
    st.subheader("Account Registry")
    with st.expander("Add New Account"):
        with st.form("add_account_form"):
            email = st.text_input("Email")
            display_name = st.text_input("Display Name")
            acc_type = st.selectbox("Account Type", ["personal", "workspace"])
            acc_status = st.selectbox(
                "Status",
                ["active", "pending", "reauthorization_required", "suspended", "unknown"],
            )
            recovery_email = st.text_input("Recovery Email (optional)")
            two_fa = st.checkbox("2FA Enabled")
            labels_raw = st.text_input("Labels (comma-separated)", placeholder="marketing, qa")
            submitted = st.form_submit_button("Create Account")
            if submitted and email:
                try:
                    payload = {
                        "email": email,
                        "display_name": display_name or None,
                        "account_type": acc_type,
                        "status": acc_status,
                        "recovery_email": recovery_email or None,
                        "two_fa_enabled": two_fa,
                        "labels": [x.strip() for x in labels_raw.split(",") if x.strip()],
                    }
                    api_post("/api/v1/accounts", json_body=payload)
                    st.success(f"Created account {email}")
                except Exception as exc:
                    st.error(f"Failed to create account: {exc}")

    col_s, col_t, col_st = st.columns(3)
    search_q = col_s.text_input("Search email / name")
    filter_type = col_t.selectbox("Filter Type", ["all", "personal", "workspace"])
    filter_status = col_st.selectbox(
        "Filter Status",
        ["all", "active", "pending", "reauthorization_required", "suspended", "unknown"],
    )

    params = {"limit": 200}
    if search_q:
        params["search"] = search_q
    if filter_type != "all":
        params["account_type"] = filter_type
    if filter_status != "all":
        params["status"] = filter_status

    try:
        data = api_get("/api/v1/accounts", params=params).json()
        st.write(f"Showing {len(data['items'])} of {data['total']} accounts")
        if data["items"]:
            st.dataframe(data["items"], use_container_width=True)
    except Exception as exc:
        st.error(f"Failed to fetch accounts: {exc}")

# --- Tab 3: Import / Export (Module F) ---
with tabs[2]:
    st.subheader("Import / Export Accounts")
    st.info("Sensitive data (passwords, refresh tokens, cookies) are never included in exports.")

    uploaded = st.file_uploader("Upload CSV, XLSX, or JSON", type=["csv", "xlsx", "json"])
    if uploaded and st.button("Import File"):
        try:
            resp = api_post(
                "/api/v1/accounts/import",
                files={"file": (uploaded.name, uploaded.getvalue())},
            )
            st.success("Import completed")
            st.json(resp.json())
        except Exception as exc:
            st.error(f"Import failed: {exc}")

    st.divider()
    export_fmt = st.selectbox("Export Format", ["csv", "xlsx", "json"])
    if st.button("Generate Export"):
        try:
            resp = api_get("/api/v1/accounts/export", params={"fmt": export_fmt})
            st.download_button(
                label=f"Download accounts_export.{export_fmt}",
                data=resp.content,
                file_name=f"accounts_export.{export_fmt}",
            )
        except Exception as exc:
            st.error(f"Export failed: {exc}")

# --- Tab 4: Gmail Sync & Messages (Module B) ---
with tabs[3]:
    st.subheader("Authorized Gmail Messages")
    col_sender, col_cat = st.columns(2)
    sender_q = col_sender.text_input("Filter Sender")
    cat_q = col_cat.selectbox("Category", ["all", "verification", "security_alert", "billing", "general"])

    msg_params = {"limit": 100}
    if sender_q:
        msg_params["sender"] = sender_q
    if cat_q != "all":
        msg_params["category"] = cat_q

    try:
        msgs = api_get("/api/v1/gmail/messages", params=msg_params).json()
        if msgs:
            st.dataframe(msgs, use_container_width=True)
        else:
            st.info("No synced emails yet.")
    except Exception as exc:
        st.error(f"Failed to fetch messages: {exc}")

# --- Tab 5: Workspace Provisioning (Module C) ---
with tabs[4]:
    st.subheader("Google Workspace Directory Sync")
    domain_input = st.text_input("Workspace Domain (optional, blank = customer default)")
    if st.button("Sync Workspace Directory"):
        try:
            params = {"domain": domain_input} if domain_input else None
            resp = httpx.post(f"{api_url}/api/v1/workspace/sync", headers=headers, params=params, timeout=30.0)
            resp.raise_for_status()
            st.success("Workspace directory synced")
            st.json(resp.json())
        except Exception as exc:
            st.error(f"Workspace sync failed: {exc}")

# --- Tab 6: Audit Logs (Module D) ---
with tabs[5]:
    st.subheader("Administrative Audit Logs")
    try:
        logs = api_get("/api/v1/audit/logs", params={"limit": 100}).json()
        if logs:
            st.dataframe(logs, use_container_width=True)
        else:
            st.info("No audit logs recorded yet.")
    except Exception as exc:
        st.error(f"Failed to load audit logs (Admin API key required): {exc}")
