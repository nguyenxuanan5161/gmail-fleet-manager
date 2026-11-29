"""Giao diện Streamlit cho Hệ thống Quản lý Tài khoản Gmail (Gmail Fleet Manager)."""

import os
import httpx
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
DEFAULT_API_KEY = os.getenv("ADMIN_API_KEY", "dev-admin-key")

ACCOUNT_TYPE_LABELS = {
    "all": "Tất cả",
    "personal": "Gmail cá nhân (@gmail.com)",
    "workspace": "Google Workspace",
}

ACCOUNT_STATUS_LABELS = {
    "all": "Tất cả",
    "active": "Đang hoạt động",
    "pending": "Chờ kích hoạt",
    "reauthorization_required": "Cần cấp quyền lại (OAuth)",
    "suspended": "Đã đình chỉ",
    "unknown": "Không rõ",
}

EMAIL_CATEGORY_LABELS = {
    "all": "Tất cả",
    "verification": "Mã xác minh / OTP",
    "security_alert": "Cảnh báo bảo mật",
    "billing": "Hóa đơn / Thanh toán",
    "general": "Thông thường",
}

st.set_page_config(page_title="Quản lý Hệ thống Gmail", layout="wide")
st.title("Hệ thống Quản lý Tài khoản Gmail")
st.caption("Quản lý tập trung tài khoản Gmail cá nhân (@gmail.com) & Google Workspace")

with st.sidebar:
    st.header("Cấu hình kết nối")
    api_url = st.text_input("Địa chỉ Backend API", value=API_BASE_URL)
    api_key = st.text_input("Khóa API (X-API-Key)", value=DEFAULT_API_KEY, type="password")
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
    "Tổng quan & Thống kê",
    "Danh sách tài khoản",
    "Nhập / Xuất dữ liệu",
    "Đồng bộ & Đọc Gmail",
    "Quản lý Google Workspace",
    "Nhật ký hoạt động",
])

# --- Tab 1: Tổng quan & Thống kê (Module G) ---
with tabs[0]:
    st.subheader("Thống kê toàn hệ thống")
    try:
        stats = api_get("/api/v1/analytics/overview").json()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Tổng số tài khoản", stats["total_accounts"])
        c2.metric("Gmail cá nhân", stats["personal_accounts"])
        c3.metric("Google Workspace", stats["workspace_accounts"])
        c4.metric("Đang hoạt động", stats["active_accounts"])

        c5, c6, c7, c8 = st.columns(4)
        c5.metric("Chờ kích hoạt", stats["pending_accounts"])
        c6.metric("Cần cấp quyền lại", stats["reauthorization_required_accounts"])
        c7.metric("Đã kết nối OAuth", stats["oauth_connected_accounts"])
        c8.metric("Email đã đồng bộ", stats["total_synced_emails"])
    except Exception as exc:
        st.error(f"Không thể tải dữ liệu thống kê từ máy chủ: {exc}")

# --- Tab 2: Danh sách tài khoản (Module A & E) ---
with tabs[1]:
    st.subheader("Quản lý danh sách tài khoản")
    with st.expander("Thêm tài khoản mới"):
        st.caption(
            "Lưu ý bảo mật: Hệ thống không lưu mật khẩu Gmail dạng văn bản thuần. "
            "Để đồng bộ thư, vui lòng kết nối qua Google OAuth 2.0."
        )
        with st.form("add_account_form"):
            email = st.text_input("Địa chỉ Email", placeholder="tenban@gmail.com")
            display_name = st.text_input("Tên hiển thị (không bắt buộc)")
            acc_type = st.selectbox(
                "Loại tài khoản",
                ["personal", "workspace"],
                format_func=lambda x: ACCOUNT_TYPE_LABELS[x],
            )
            acc_status = st.selectbox(
                "Trạng thái",
                ["active", "pending", "reauthorization_required", "suspended", "unknown"],
                format_func=lambda x: ACCOUNT_STATUS_LABELS[x],
            )
            recovery_email = st.text_input("Email khôi phục (không bắt buộc)")
            two_fa = st.checkbox("Đã bật xác thực 2 bước (2FA)")
            labels_raw = st.text_input("Nhãn phân loại (cách nhau bằng dấu phẩy)", placeholder="marketing, banhang, qa")
            submitted = st.form_submit_button("Thêm tài khoản")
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
                    st.success(f"Đã thêm tài khoản {email} thành công!")
                except Exception as exc:
                    st.error(f"Thêm tài khoản thất bại: {exc}")

    col_s, col_t, col_st = st.columns(3)
    search_q = col_s.text_input("Tìm theo email hoặc tên")
    filter_type = col_t.selectbox(
        "Lọc theo loại tài khoản",
        ["all", "personal", "workspace"],
        format_func=lambda x: ACCOUNT_TYPE_LABELS[x],
    )
    filter_status = col_st.selectbox(
        "Lọc theo trạng thái",
        ["all", "active", "pending", "reauthorization_required", "suspended", "unknown"],
        format_func=lambda x: ACCOUNT_STATUS_LABELS[x],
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
        st.write(f"Đang hiển thị {len(data['items'])} / {data['total']} tài khoản")
        if data["items"]:
            st.dataframe(data["items"], width="stretch")
        else:
            st.info("Chưa có tài khoản nào phù hợp.")
    except Exception as exc:
        st.error(f"Không thể tải danh sách tài khoản: {exc}")

# --- Tab 3: Nhập / Xuất dữ liệu (Module F) ---
with tabs[2]:
    st.subheader("Nhập / Xuất danh sách tài khoản")
    st.info("Dữ liệu nhạy cảm (mật khẩu, refresh token, cookie) sẽ không bao giờ có trong tệp xuất ra.")

    uploaded = st.file_uploader("Tải lên tệp CSV, XLSX hoặc JSON", type=["csv", "xlsx", "json"])
    if uploaded and st.button("Bắt đầu nhập dữ liệu"):
        try:
            resp = api_post(
                "/api/v1/accounts/import",
                files={"file": (uploaded.name, uploaded.getvalue())},
            )
            st.success("Nhập dữ liệu hoàn tất!")
            st.json(resp.json())
        except Exception as exc:
            st.error(f"Nhập dữ liệu thất bại: {exc}")

    st.divider()
    export_fmt = st.selectbox("Định dạng tệp xuất", ["csv", "xlsx", "json"])
    if st.button("Tạo tệp xuất"):
        try:
            resp = api_get("/api/v1/accounts/export", params={"fmt": export_fmt})
            st.download_button(
                label=f"Tải xuống accounts_export.{export_fmt}",
                data=resp.content,
                file_name=f"accounts_export.{export_fmt}",
            )
        except Exception as exc:
            st.error(f"Xuất dữ liệu thất bại: {exc}")

# --- Tab 4: Đồng bộ & Đọc Gmail (Module B) ---
with tabs[3]:
    st.subheader("Kết nối OAuth & Lấy mã xác thực (OTP) từ Gmail")

    try:
        acc_resp = api_get("/api/v1/accounts", params={"limit": 200}).json()
        acc_items = acc_resp.get("items", [])
    except Exception as exc:
        acc_items = []
        st.error(f"Không thể tải danh sách tài khoản: {exc}")

    if acc_items:
        unconnected = [acc for acc in acc_items if not acc.get("oauth_connected")]
        if unconnected:
            with st.expander(
                f"Kết nối nhanh OAuth (1 bấm / email) — còn {len(unconnected)} tài khoản chưa kết nối",
                expanded=True,
            ):
                st.caption(
                    "Mỗi nút bên dưới đã gắn sẵn `login_hint` đúng email đó để Google tự chọn sẵn tài khoản "
                    "(bạn chỉ cần bấm mở và xác nhận Cho phép trên trang Google)."
                )
                for acc in unconnected[:30]:
                    row_c1, row_c2 = st.columns([3, 2])
                    row_c1.write(f"**{acc['email']}** (ID: `{acc['id']}`)")
                    try:
                        auth_data = api_get(f"/api/v1/gmail/accounts/{acc['id']}/oauth/authorize").json()
                        auth_url = auth_data["authorization_url"]
                        if "CONFIGURE_GOOGLE_CLIENT_ID" in auth_url:
                            row_c2.warning("Chưa cấu hình `.env`")
                        else:
                            row_c2.link_button("Kết nối Gmail ngay", auth_url, type="primary")
                    except Exception as exc:
                        row_c2.error(f"Lỗi: {exc}")
                if len(unconnected) > 30:
                    st.info(f"Đang hiển thị 30 / {len(unconnected)} tài khoản chưa kết nối. Kết nối xong bấm F5 để nạp tiếp.")

        acc_options = {
            acc["id"]: f"{acc['email']} ({'Đã kết nối OAuth' if acc.get('oauth_connected') else 'Chưa kết nối OAuth'})"
            for acc in acc_items
        }
        selected_acc_id = st.selectbox(
            "Chọn tài khoản Gmail để kết nối hoặc lấy mã OTP",
            options=list(acc_options.keys()),
            format_func=lambda x: acc_options[x],
        )

        col_oauth, col_sync = st.columns(2)
        with col_oauth:
            st.markdown("**Bước 1: Cấp quyền đọc thư (OAuth 2.0)**")
            if st.button("Lấy link kết nối Gmail (OAuth 2.0)", key="btn_get_oauth_url"):
                try:
                    auth_data = api_get(f"/api/v1/gmail/accounts/{selected_acc_id}/oauth/authorize").json()
                    auth_url = auth_data["authorization_url"]
                    if "CONFIGURE_GOOGLE_CLIENT_ID" in auth_url:
                        st.warning(
                            "Chưa cấu hình `GOOGLE_CLIENT_ID` và `GOOGLE_CLIENT_SECRET` trong tệp `.env`. "
                            "Hãy dán thông tin từ Google Cloud Console vào tệp `.env` rồi khởi động lại backend."
                        )
                    else:
                        st.success("Đã tạo đường dẫn cấp quyền Google OAuth 2.0!")
                        st.link_button(
                            "Mở trang Google để cấp quyền đọc Gmail",
                            auth_url,
                            type="primary",
                        )
                except Exception as exc:
                    st.error(f"Không thể tạo link OAuth: {exc}")

        with col_sync:
            st.markdown("**Bước 2: Đồng bộ hộp thư & Tách mã OTP**")
            max_msgs = st.number_input("Số thư mới nhất cần quét", min_value=1, max_value=50, value=10, step=1)
            if st.button("Đồng bộ thư & Lấy mã OTP ngay", type="primary", key="btn_sync_otp"):
                try:
                    sync_res = api_post(
                        f"/api/v1/gmail/accounts/{selected_acc_id}/sync",
                        json_body={"max_results": int(max_msgs)},
                    ).json()
                    if sync_res["status"] == "success":
                        st.success(f"Đồng bộ thành công! Đã quét {sync_res['messages_fetched']} thư mới nhất.")
                        otp_emails = [m for m in sync_res.get("emails", []) if m.get("verification_code")]
                        if otp_emails:
                            latest = otp_emails[0]
                            st.info(
                                f"Mã xác thực mới nhất từ **{latest['sender']}** "
                                f"(Tiêu đề: *{latest['subject']}*):"
                            )
                            st.code(latest["verification_code"], language=None)
                        else:
                            st.info("Chưa tìm thấy mã OTP trong các thư vừa quét.")
                    elif sync_res["status"] == "auth_error":
                        st.warning(
                            "Tài khoản chưa kết nối Google OAuth 2.0 hoặc quyền đã hết hạn. "
                            "Hãy bấm nút **Lấy link kết nối Gmail (OAuth 2.0)** ở bên trái trước."
                        )
                    else:
                        st.error(f"Đồng bộ lỗi ({sync_res['status']}): {sync_res.get('error_detail')}")
                except Exception as exc:
                    st.error(f"Đồng bộ thư thất bại: {exc}")
    else:
        st.info("Chưa có tài khoản nào. Hãy thêm tài khoản ở tab **Danh sách tài khoản** trước.")

    st.divider()
    col_bulk, col_autopoll = st.columns(2)
    with col_bulk:
        st.markdown("**Đồng bộ hàng loạt (nhiều tài khoản)**")
        bulk_max = st.number_input("Số thư mới nhất mỗi tài khoản", min_value=1, max_value=50, value=10, step=1, key="bulk_max")
        if st.button("Đồng bộ tất cả tài khoản đã kết nối OAuth", key="btn_bulk_sync"):
            try:
                bulk_res = api_post(
                    "/api/v1/gmail/sync/bulk",
                    json_body={"max_results": int(bulk_max)},
                ).json()
                st.success(
                    f"Hoàn tất đồng bộ {bulk_res['total_accounts']} tài khoản: "
                    f"{bulk_res['succeeded']} thành công, {bulk_res['failed']} lỗi."
                )
                if bulk_res["results"]:
                    st.dataframe(bulk_res["results"], width="stretch")
                else:
                    st.info("Chưa có tài khoản nào kết nối Google OAuth 2.0.")
            except Exception as exc:
                st.error(f"Đồng bộ hàng loạt thất bại: {exc}")

    with col_autopoll:
        st.markdown("**Chờ & Lấy mã OTP tự động (cho Vbee Pro / Web)**")
        otp_email = st.text_input(
            "Email tổng cần quét hộp thư (VD: linhthai200513@gmail.com)",
            value=acc_items[0]["email"] if acc_items else "",
            key="otp_email_input",
        )
        otp_to_email = st.text_input(
            "Lọc email nhận gốc (to_email, khi dùng chuyển tiếp — VD: mail1@gmail.com)",
            key="otp_to_email_input",
        )
        otp_sender = st.text_input("Lọc người gửi (không bắt buộc, VD: vbee)", key="otp_sender_input")
        otp_timeout = st.number_input("Chờ tối đa (giây)", min_value=0, max_value=120, value=30, step=5, key="otp_timeout")
        if st.button("Chờ & Lấy mã OTP tự động", type="primary", key="btn_otp_fetch"):
            if not otp_email.strip():
                st.warning("Vui lòng nhập địa chỉ email.")
            else:
                with st.spinner("Đang tự động quét Gmail chờ mã OTP..."):
                    try:
                        resp = httpx.post(
                            f"{api_url}/api/v1/gmail/otp/fetch",
                            headers=headers,
                            json={
                                "email": otp_email.strip(),
                                "to_email": otp_to_email.strip() or None,
                                "sender": otp_sender.strip() or None,
                                "timeout_seconds": int(otp_timeout),
                                "poll_interval_seconds": 3,
                            },
                            timeout=max(30.0, float(otp_timeout) + 20.0),
                        )
                        resp.raise_for_status()
                        otp_res = resp.json()
                        if otp_res["found"]:
                            st.success(f"Đã tìm thấy mã OTP sau {otp_res['attempts']} lần quét!")
                            st.code(otp_res["code"], language=None)
                            st.caption(
                                f"Gửi tới: {otp_res.get('to_email') or otp_res['email']} | "
                                f"Từ: {otp_res['sender']} | Tiêu đề: {otp_res['subject']}"
                            )
                        elif otp_res["status"] == "auth_error":
                            st.warning("Tài khoản chưa kết nối Google OAuth 2.0 hoặc token đã hết hạn.")
                        else:
                            st.info(otp_res.get("detail") or "Hết thời gian chờ nhưng chưa thấy mã OTP mới.")
                    except Exception as exc:
                        st.error(f"Không thể lấy mã OTP: {exc}")

    st.divider()
    st.subheader("Hộp thư Gmail đã đồng bộ")
    col_sender, col_cat = st.columns(2)
    sender_q = col_sender.text_input("Lọc theo người gửi")
    cat_q = col_cat.selectbox(
        "Phân loại thư",
        ["all", "verification", "security_alert", "billing", "general"],
        format_func=lambda x: EMAIL_CATEGORY_LABELS[x],
    )

    msg_params = {"limit": 100}
    if sender_q:
        msg_params["sender"] = sender_q
    if cat_q != "all":
        msg_params["category"] = cat_q

    try:
        msgs = api_get("/api/v1/gmail/messages", params=msg_params).json()
        if msgs:
            st.dataframe(msgs, width="stretch")
        else:
            st.info("Chưa có email nào được đồng bộ.")
    except Exception as exc:
        st.error(f"Không thể tải danh sách email: {exc}")

# --- Tab 5: Quản lý Google Workspace (Module C) ---
with tabs[4]:
    st.subheader("Đồng bộ danh bạ Google Workspace")
    domain_input = st.text_input("Tên miền Workspace (không bắt buộc, để trống = mặc định)")
    if st.button("Đồng bộ Google Workspace"):
        try:
            params = {"domain": domain_input} if domain_input else None
            resp = httpx.post(f"{api_url}/api/v1/workspace/sync", headers=headers, params=params, timeout=30.0)
            resp.raise_for_status()
            st.success("Đồng bộ danh bạ Workspace thành công!")
            st.json(resp.json())
        except Exception as exc:
            st.error(f"Đồng bộ Workspace thất bại: {exc}")

# --- Tab 6: Nhật ký hoạt động (Module D) ---
with tabs[5]:
    st.subheader("Nhật ký kiểm toán & hoạt động hệ thống")
    try:
        logs = api_get("/api/v1/audit/logs", params={"limit": 100}).json()
        if logs:
            st.dataframe(logs, width="stretch")
        else:
            st.info("Chưa có nhật ký hoạt động nào được ghi nhận.")
    except Exception as exc:
        st.error(f"Không thể tải nhật ký (yêu cầu khóa API quyền Admin): {exc}")
