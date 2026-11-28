"""Google Workspace Provisioning API endpoints (Module C)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.schemas.account import AccountResponse
from app.schemas.workspace import (
    WorkspaceGroupMemberRequest,
    WorkspaceGroupResponse,
    WorkspaceSyncSummary,
    WorkspaceUserCreate,
    WorkspaceUserUpdate,
)
from app.security.permissions import Principal, Role, record_audit_log, require_role
from app.services.account_service import AccountService, to_account_response
from app.services.workspace_service import WorkspaceService

router = APIRouter(prefix="/api/v1/workspace", tags=["Workspace"])


def get_workspace_service() -> WorkspaceService:
    return WorkspaceService()


@router.post("/users", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def provision_workspace_user(
    payload: WorkspaceUserCreate,
    db: Session = Depends(get_db),
    service: WorkspaceService = Depends(get_workspace_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    try:
        account = service.provision_user(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="workspace.user_provision",
        target_type="account",
        target_id=str(account.id),
        details={"email": account.email, "org_unit_path": payload.org_unit_path},
    )
    return to_account_response(account)


@router.patch("/users/{account_id}", response_model=AccountResponse)
def update_workspace_user(
    account_id: int,
    payload: WorkspaceUserUpdate,
    db: Session = Depends(get_db),
    service: WorkspaceService = Depends(get_workspace_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    try:
        updated = service.update_user(db, account, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="workspace.user_update",
        target_type="account",
        target_id=str(account.id),
        details=payload.model_dump(exclude_unset=True),
    )
    return to_account_response(updated)


@router.post("/users/{account_id}/suspend", response_model=AccountResponse)
def suspend_workspace_user(
    account_id: int,
    db: Session = Depends(get_db),
    service: WorkspaceService = Depends(get_workspace_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    try:
        updated = service.set_user_suspended(db, account, suspended=True)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="workspace.user_suspend",
        target_type="account",
        target_id=str(account.id),
        details={"email": account.email},
    )
    return to_account_response(updated)


@router.post("/users/{account_id}/activate", response_model=AccountResponse)
def activate_workspace_user(
    account_id: int,
    db: Session = Depends(get_db),
    service: WorkspaceService = Depends(get_workspace_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    try:
        updated = service.set_user_suspended(db, account, suspended=False)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="workspace.user_activate",
        target_type="account",
        target_id=str(account.id),
        details={"email": account.email},
    )
    return to_account_response(updated)


@router.post("/sync", response_model=WorkspaceSyncSummary)
def sync_workspace_directory(
    domain: str | None = Query(default=None),
    db: Session = Depends(get_db),
    service: WorkspaceService = Depends(get_workspace_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    try:
        summary = service.sync_directory(db, domain=domain)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="workspace.directory_sync",
        target_type="workspace",
        target_id=domain or "all",
        details=summary.model_dump(),
    )
    return summary


@router.post("/groups/{group_key}/members", response_model=WorkspaceGroupResponse)
def add_workspace_group_member(
    group_key: str,
    payload: WorkspaceGroupMemberRequest,
    db: Session = Depends(get_db),
    service: WorkspaceService = Depends(get_workspace_service),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    try:
        service.add_group_member(group_key, payload.member_email, role=payload.role)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="workspace.group_add_member",
        target_type="workspace_group",
        target_id=group_key,
        details={"member_email": payload.member_email, "role": payload.role},
    )
    return WorkspaceGroupResponse(
        group_key=group_key,
        member_email=payload.member_email.strip().lower(),
        role=payload.role,
        status="added",
    )
