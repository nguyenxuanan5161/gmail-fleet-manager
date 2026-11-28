# Gmail Fleet Manager

Hệ thống quản lý tập trung **100–500+ tài khoản Gmail cá nhân (`@gmail.com`) và Google Workspace**, xây dựng bằng **Python + FastAPI + SQLAlchemy + Alembic + PostgreSQL + Celery/Redis + Streamlit**.

## Nguyên tắc thiết kế & tuân thủ

- **Gmail cá nhân (`@gmail.com`)**: Quản lý thông tin, nhãn, trạng thái và tích hợp đọc/đồng bộ thư qua **Gmail API + OAuth 2.0** (phạm vi quyền tối thiểu `gmail.readonly`). Không lưu mật khẩu văn bản thuần hay cookie phiên đăng nhập.
- **Google Workspace**: Hỗ trợ tạo, cập nhật, đình chỉ, kích hoạt, quản lý nhóm và đồng bộ danh sách người dùng qua **Google Admin SDK Directory API** (chỉ áp dụng cho domain Workspace bạn quản trị).
- **Bảo mật**: OAuth access/refresh tokens được mã hóa đối xứng (Fernet/AES) qua `SecretManager` trước khi lưu DB; phân quyền quản trị theo vai trò RBAC (`admin`, `operator`, `viewer`); mọi thao tác đều ghi `audit_logs`.

## Các module đã triển khai

| Module | Chức năng chính | Endpoint chính |
|---|---|---|
| **A — Account Registry** | CRUD tài khoản, gắn nhãn, tìm kiếm, chống trùng email | `/api/v1/accounts` |
| **B — Gmail Management** | OAuth 2.0, đồng bộ hộp thư, tìm kiếm email, trích xuất mã xác minh | `/api/v1/gmail/*` |
| **C — Workspace Provisioning** | Tạo/cập nhật/đình chỉ/kích hoạt user, quản lý nhóm, sync Directory | `/api/v1/workspace/*` |
| **D — Security Manager** | Mã hóa OAuth token, theo dõi recovery email & 2FA, RBAC, Audit Logs | `/api/v1/audit/logs` |
| **E — Account Health Monitor** | Theo dõi trạng thái (`active`, `pending`, `reauthorization_required`, `suspended`, `unknown`), phân biệt lỗi mạng/auth | `/api/v1/accounts/{id}/health` |
| **F — Import / Export** | Nhập/xuất CSV, XLSX, JSON (chỉ xuất dữ liệu an toàn, không kèm secret) | `/api/v1/accounts/import`, `/export` |
| **G — Analytics** | Thống kê toàn đội tài khoản, trạng thái OAuth, 2FA, số email đã đồng bộ | `/api/v1/analytics/overview` |

## Chạy nhanh trên máy local

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env

# Khởi chạy FastAPI backend (mặc định dùng SQLite nếu chưa cấu hình PostgreSQL)
uvicorn app.main:app --reload

# Khởi chạy Streamlit Dashboard (terminal khác)
streamlit run frontend/dashboard.py
```

Tài liệu Swagger UI: `http://localhost:8000/docs`

## Chạy bằng Docker Compose (PostgreSQL + Redis + Celery + API + Dashboard)

```bash
docker compose up --build
```

- FastAPI API: `http://localhost:8000/docs`
- Streamlit Dashboard: `http://localhost:8501`

## Chạy kiểm thử tự động

```bash
pytest -v
```
