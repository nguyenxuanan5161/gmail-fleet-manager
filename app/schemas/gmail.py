"""Pydantic schemas for Gmail OAuth 2.0 and Email Management (Module B)."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class OAuthAuthorizeResponse(BaseModel):
    account_id: int
    authorization_url: str
    scopes: list[str]


class OAuthConnectRequest(BaseModel):
    """Store OAuth 2.0 tokens obtained via authorized Google OAuth consent flow."""

    access_token: str = Field(..., min_length=10)
    refresh_token: str | None = None
    scopes: list[str] = Field(
        default_factory=lambda: ["https://www.googleapis.com/auth/gmail.readonly"]
    )
    expires_in_seconds: int = Field(default=3600, ge=60)


class OAuthStatusResponse(BaseModel):
    account_id: int
    email: str
    connected: bool
    status: str
    scopes: list[str]
    token_expires_at: datetime | None
    last_refreshed_at: datetime | None


class SyncedEmailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account: str
    gmail_message_id: str
    sender: str
    recipient: str | None = None
    subject: str
    snippet: str | None
    category: str
    verification_code: str | None
    received_at: datetime


class EmailSyncRequest(BaseModel):
    query: str | None = Field(default=None, description="Gmail search query (e.g. 'from:service@example.com')")
    max_results: int = Field(default=20, ge=1, le=100)


class EmailSyncResult(BaseModel):
    account_id: int
    email: str
    status: str
    messages_fetched: int
    error_category: str | None = None
    error_detail: str | None = None
    emails: list[SyncedEmailResponse] = Field(default_factory=list)


class OtpFetchRequest(BaseModel):
    """Auto-poll a Gmail account until a fresh verification/OTP code arrives."""

    email: str = Field(..., description="Địa chỉ Gmail tổng cần quét hộp thư (VD: linhthai200513@gmail.com)")
    to_email: str | None = Field(
        default=None,
        description="Lọc theo email nhận gốc khi dùng chuyển tiếp (VD: mail1@gmail.com)",
    )
    sender: str | None = Field(default=None, description="Lọc theo người gửi (VD: vbee, google)")
    subject_contains: str | None = Field(default=None, description="Lọc theo từ khóa trong tiêu đề thư")
    since_seconds: int = Field(default=300, ge=10, le=86400, description="Chỉ lấy thư mới trong N giây gần đây")
    timeout_seconds: int = Field(default=30, ge=0, le=180, description="Thời gian chờ tối đa (giây); 0 = kiểm tra 1 lần")
    poll_interval_seconds: int = Field(default=3, ge=1, le=30, description="Chu kỳ kiểm tra lại (giây)")
    max_results: int = Field(default=10, ge=1, le=50)


class OtpFetchResponse(BaseModel):
    found: bool
    email: str
    to_email: str | None = None
    code: str | None = None
    sender: str | None = None
    subject: str | None = None
    snippet: str | None = None
    received_at: datetime | None = None
    attempts: int
    status: str
    detail: str | None = None


class BulkSyncRequest(BaseModel):
    """Sync multiple Gmail accounts in one request (all OAuth-connected accounts if omitted)."""

    account_ids: list[int] | None = Field(default=None, description="Danh sách ID tài khoản; để trống = tất cả tài khoản đã kết nối OAuth")
    query: str | None = None
    max_results: int = Field(default=10, ge=1, le=50)


class BulkSyncItemResult(BaseModel):
    account_id: int
    email: str
    status: str
    messages_fetched: int
    latest_verification_code: str | None = None
    error_detail: str | None = None


class BulkSyncResponse(BaseModel):
    total_accounts: int
    succeeded: int
    failed: int
    results: list[BulkSyncItemResult] = Field(default_factory=list)
