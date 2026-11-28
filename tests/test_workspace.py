"""Tests for Google Workspace Provisioning via Admin SDK (Module C)."""

from app.main import app
from app.routers.workspace import get_workspace_service
from app.services.workspace_service import DirectoryUser, WorkspaceService


class FakeWorkspaceClient:
    def __init__(self):
        self.users: dict[str, DirectoryUser] = {}
        self.groups: dict[str, list[tuple[str, str]]] = {}

    def create_user(self, payload):
        user = DirectoryUser(
            external_id=f"ws-{len(self.users) + 1}",
            primary_email=payload.primary_email,
            full_name=f"{payload.given_name} {payload.family_name}",
            suspended=False,
            is_enrolled_in_2sv=False,
            org_unit_path=payload.org_unit_path,
        )
        self.users[user.primary_email] = user
        return user

    def update_user(self, email, payload):
        user = self.users[email]
        user.full_name = f"{payload.given_name or 'Updated'} {payload.family_name or 'User'}"
        return user

    def set_suspended(self, email, suspended):
        user = self.users[email]
        user.suspended = suspended
        return user

    def list_users(self, domain=None):
        return list(self.users.values())

    def add_group_member(self, group_key, member_email, role="MEMBER"):
        self.groups.setdefault(group_key, []).append((member_email, role))
        return {"email": member_email, "role": role}


def test_workspace_rejects_personal_gmail_domain(client, admin_headers):
    resp = client.post(
        "/api/v1/workspace/users",
        headers=admin_headers,
        json={
            "primary_email": "nope@gmail.com",
            "given_name": "Personal",
            "family_name": "User",
            "initial_password": "TempPassword123!",
        },
    )
    assert resp.status_code == 422


def test_workspace_user_lifecycle_and_directory_sync(client, admin_headers):
    fake_ws = FakeWorkspaceClient()
    fake_ws.users["existing@company.com"] = DirectoryUser(
        external_id="ws-existing",
        primary_email="existing@company.com",
        full_name="Existing Admin",
        suspended=False,
        is_enrolled_in_2sv=True,
    )
    app.dependency_overrides[get_workspace_service] = lambda: WorkspaceService(client=fake_ws)
    try:
        # Provision new Workspace user
        create_resp = client.post(
            "/api/v1/workspace/users",
            headers=admin_headers,
            json={
                "primary_email": "alice@company.com",
                "given_name": "Alice",
                "family_name": "Nguyen",
                "initial_password": "TempPassword123!",
                "labels": ["engineering"],
            },
        )
        assert create_resp.status_code == 201
        alice = create_resp.json()
        assert alice["account_type"] == "workspace"
        assert alice["status"] == "active"

        # Suspend and re-activate
        susp = client.post(f"/api/v1/workspace/users/{alice['id']}/suspend", headers=admin_headers)
        assert susp.status_code == 200
        assert susp.json()["status"] == "suspended"

        act = client.post(f"/api/v1/workspace/users/{alice['id']}/activate", headers=admin_headers)
        assert act.status_code == 200
        assert act.json()["status"] == "active"

        # Add to Workspace group
        grp = client.post(
            "/api/v1/workspace/groups/team@company.com/members",
            headers=admin_headers,
            json={"member_email": "alice@company.com", "role": "MEMBER"},
        )
        assert grp.status_code == 200
        assert grp.json()["status"] == "added"

        # Sync directory into local registry
        sync = client.post("/api/v1/workspace/sync", headers=admin_headers)
        assert sync.status_code == 200
        assert sync.json()["created"] == 1
        assert sync.json()["updated"] == 1
        assert sync.json()["total_directory_users"] == 2
    finally:
        app.dependency_overrides.pop(get_workspace_service, None)

