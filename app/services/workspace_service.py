"""Google Workspace Provisioning service via Admin SDK Directory API (Module C)."""

from dataclasses import dataclass
from typing import Protocol
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.account import Account, AccountLabel, AccountStatus, AccountType
from app.schemas.workspace import WorkspaceSyncSummary, WorkspaceUserCreate, WorkspaceUserUpdate

WORKSPACE_ADMIN_SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
]


@dataclass
class DirectoryUser:
    external_id: str
    primary_email: str
    full_name: str
    suspended: bool
    is_enrolled_in_2sv: bool = False
    org_unit_path: str = "/"


class WorkspaceAdminClientProtocol(Protocol):
    """Protocol for Google Admin SDK Directory API client (injectable for tests)."""

    def create_user(self, payload: WorkspaceUserCreate) -> DirectoryUser: ...
    def update_user(self, email: str, payload: WorkspaceUserUpdate) -> DirectoryUser: ...
    def set_suspended(self, email: str, suspended: bool) -> DirectoryUser: ...
    def list_users(self, domain: str | None = None) -> list[DirectoryUser]: ...
    def add_group_member(self, group_key: str, member_email: str, role: str = "MEMBER") -> dict: ...


class GoogleWorkspaceAdminClient:
    """Production Google Admin SDK Directory API client using Service Account + DWD."""

    def _build_service(self):
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        settings = get_settings()
        if not settings.google_workspace_service_account_file or not settings.google_workspace_delegated_admin:
            raise RuntimeError(
                "Google Workspace Admin SDK is not configured. Set "
                "GOOGLE_WORKSPACE_SERVICE_ACCOUNT_FILE and GOOGLE_WORKSPACE_DELEGATED_ADMIN."
            )

        creds = service_account.Credentials.from_service_account_file(
            settings.google_workspace_service_account_file,
            scopes=WORKSPACE_ADMIN_SCOPES,
            subject=settings.google_workspace_delegated_admin,
        )
        return build("admin", "directory_v1", credentials=creds, cache_discovery=False)

    @staticmethod
    def _to_directory_user(data: dict) -> DirectoryUser:
        name = data.get("name", {})
        full_name = name.get("fullName") or f"{name.get('givenName', '')} {name.get('familyName', '')}".strip()
        return DirectoryUser(
            external_id=str(data.get("id", "")),
            primary_email=data["primaryEmail"].lower(),
            full_name=full_name,
            suspended=bool(data.get("suspended", False)),
            is_enrolled_in_2sv=bool(data.get("isEnrolledIn2Sv", False)),
            org_unit_path=data.get("orgUnitPath", "/"),
        )

    def create_user(self, payload: WorkspaceUserCreate) -> DirectoryUser:
        service = self._build_service()
        body = {
            "primaryEmail": payload.primary_email,
            "name": {
                "givenName": payload.given_name,
                "familyName": payload.family_name,
            },
            "password": payload.initial_password,
            "changePasswordAtNextLogin": payload.change_password_at_next_login,
            "orgUnitPath": payload.org_unit_path,
        }
        created = service.users().insert(body=body).execute()
        return self._to_directory_user(created)

    def update_user(self, email: str, payload: WorkspaceUserUpdate) -> DirectoryUser:
        service = self._build_service()
        body: dict = {}
        name_patch: dict = {}
        if payload.given_name is not None:
            name_patch["givenName"] = payload.given_name
        if payload.family_name is not None:
            name_patch["familyName"] = payload.family_name
        if name_patch:
            body["name"] = name_patch
        if payload.org_unit_path is not None:
            body["orgUnitPath"] = payload.org_unit_path
        updated = service.users().patch(userKey=email, body=body).execute()
        return self._to_directory_user(updated)

    def set_suspended(self, email: str, suspended: bool) -> DirectoryUser:
        service = self._build_service()
        updated = service.users().patch(userKey=email, body={"suspended": suspended}).execute()
        return self._to_directory_user(updated)

    def list_users(self, domain: str | None = None) -> list[DirectoryUser]:
        service = self._build_service()
        settings = get_settings()
        users: list[DirectoryUser] = []
        page_token: str | None = None

        while True:
            kwargs: dict = {"maxResults": 200}
            if domain:
                kwargs["domain"] = domain
            else:
                kwargs["customer"] = settings.google_workspace_customer_id
            if page_token:
                kwargs["pageToken"] = page_token

            resp = service.users().list(**kwargs).execute()
            for item in resp.get("users", []):
                users.append(self._to_directory_user(item))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return users

    def add_group_member(self, group_key: str, member_email: str, role: str = "MEMBER") -> dict:
        service = self._build_service()
        return (
            service.members()
            .insert(groupKey=group_key, body={"email": member_email, "role": role})
            .execute()
        )


class WorkspaceService:
    """Orchestrates Google Workspace user/group lifecycle and local registry sync."""

    def __init__(self, client: WorkspaceAdminClientProtocol | None = None) -> None:
        self.client = client or GoogleWorkspaceAdminClient()

    def provision_user(self, db: Session, payload: WorkspaceUserCreate) -> Account:
        """Create a Workspace user via Admin SDK and register it locally (never storing password)."""
        existing = db.query(Account).filter(Account.email == payload.primary_email).first()
        if existing:
            raise ValueError(f"Account already exists in registry: {payload.primary_email}")

        directory_user = self.client.create_user(payload)
        domain = directory_user.primary_email.split("@")[-1]

        account = Account(
            email=directory_user.primary_email,
            display_name=directory_user.full_name,
            account_type=AccountType.WORKSPACE.value,
            status=AccountStatus.SUSPENDED.value if directory_user.suspended else AccountStatus.ACTIVE.value,
            two_fa_enabled=directory_user.is_enrolled_in_2sv,
            workspace_domain=domain,
            workspace_external_id=directory_user.external_id,
        )
        for lbl in sorted({x.strip().lower() for x in payload.labels if x.strip()}):
            account.labels.append(AccountLabel(name=lbl))

        db.add(account)
        db.commit()
        db.refresh(account)
        return account

    def update_user(self, db: Session, account: Account, payload: WorkspaceUserUpdate) -> Account:
        if account.account_type != AccountType.WORKSPACE.value:
            raise ValueError("Only Workspace accounts can be updated via Admin SDK")

        directory_user = self.client.update_user(account.email, payload)
        account.display_name = directory_user.full_name
        account.workspace_external_id = directory_user.external_id or account.workspace_external_id
        db.commit()
        db.refresh(account)
        return account

    def set_user_suspended(self, db: Session, account: Account, suspended: bool) -> Account:
        if account.account_type != AccountType.WORKSPACE.value:
            raise ValueError("Only Workspace accounts can be suspended/activated via Admin SDK")

        directory_user = self.client.set_suspended(account.email, suspended)
        account.status = AccountStatus.SUSPENDED.value if directory_user.suspended else AccountStatus.ACTIVE.value
        db.commit()
        db.refresh(account)
        return account

    def sync_directory(self, db: Session, domain: str | None = None) -> WorkspaceSyncSummary:
        """Pull all Workspace users from Admin SDK and upsert into local Account Registry."""
        directory_users = self.client.list_users(domain=domain)
        created = 0
        updated = 0

        for user in directory_users:
            acc = db.query(Account).filter(Account.email == user.primary_email).first()
            desired_status = AccountStatus.SUSPENDED.value if user.suspended else AccountStatus.ACTIVE.value
            user_domain = user.primary_email.split("@")[-1]

            if acc:
                acc.display_name = user.full_name or acc.display_name
                acc.account_type = AccountType.WORKSPACE.value
                acc.status = desired_status
                acc.two_fa_enabled = user.is_enrolled_in_2sv
                acc.workspace_domain = user_domain
                acc.workspace_external_id = user.external_id
                updated += 1
            else:
                acc = Account(
                    email=user.primary_email,
                    display_name=user.full_name,
                    account_type=AccountType.WORKSPACE.value,
                    status=desired_status,
                    two_fa_enabled=user.is_enrolled_in_2sv,
                    workspace_domain=user_domain,
                    workspace_external_id=user.external_id,
                )
                db.add(acc)
                created += 1

        db.commit()
        return WorkspaceSyncSummary(
            domain=domain,
            created=created,
            updated=updated,
            total_directory_users=len(directory_users),
        )

    def add_group_member(self, group_key: str, member_email: str, role: str = "MEMBER") -> dict:
        return self.client.add_group_member(group_key, member_email.strip().lower(), role=role)
