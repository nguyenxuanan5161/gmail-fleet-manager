"""Pydantic schemas for Google Workspace Provisioning (Module C)."""

from pydantic import BaseModel, Field, field_validator


class WorkspaceUserCreate(BaseModel):
    primary_email: str = Field(..., min_length=5, max_length=320)
    given_name: str = Field(..., min_length=1, max_length=120)
    family_name: str = Field(..., min_length=1, max_length=120)
    initial_password: str = Field(
        ...,
        min_length=8,
        description="Transient initial password sent to Google Admin SDK; never persisted in local DB.",
    )
    org_unit_path: str = Field(default="/")
    change_password_at_next_login: bool = True
    labels: list[str] = Field(default_factory=list)

    @field_validator("primary_email")
    @classmethod
    def validate_workspace_email(cls, value: str) -> str:
        email = value.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1]:
            raise ValueError("Invalid email format")
        domain = email.split("@")[-1]
        if domain in ("gmail.com", "googlemail.com"):
            raise ValueError(
                "Workspace provisioning only applies to managed Workspace domains, not personal @gmail.com accounts"
            )
        return email


class WorkspaceUserUpdate(BaseModel):
    given_name: str | None = Field(default=None, min_length=1, max_length=120)
    family_name: str | None = Field(default=None, min_length=1, max_length=120)
    org_unit_path: str | None = None


class WorkspaceGroupMemberRequest(BaseModel):
    member_email: str = Field(..., min_length=5, max_length=320)
    role: str = Field(default="MEMBER", pattern="^(MEMBER|MANAGER|OWNER)$")


class WorkspaceSyncSummary(BaseModel):
    domain: str | None
    created: int
    updated: int
    total_directory_users: int


class WorkspaceGroupResponse(BaseModel):
    group_key: str
    member_email: str
    role: str
    status: str
