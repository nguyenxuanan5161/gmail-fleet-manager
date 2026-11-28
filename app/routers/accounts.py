"""Account Registry, Health Monitor, and Import/Export API endpoints."""

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.account import AccountStatus, AccountType
from app.schemas.account import (
    AccountCreate,
    AccountHealthUpdate,
    AccountListResponse,
    AccountResponse,
    AccountUpdate,
    ImportSummary,
)
from app.security.permissions import Principal, Role, record_audit_log, require_role
from app.services.account_service import AccountService, to_account_response

router = APIRouter(prefix="/api/v1/accounts", tags=["Accounts"])


@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    try:
        account = AccountService.create_account(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="account.create",
        target_type="account",
        target_id=str(account.id),
        details={"email": account.email, "account_type": account.account_type},
    )
    return to_account_response(account)


@router.get("", response_model=AccountListResponse)
def list_accounts(
    search: str | None = Query(default=None),
    account_type: AccountType | None = Query(default=None),
    status_filter: AccountStatus | None = Query(default=None, alias="status"),
    label: str | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.VIEWER)),
):
    total, items = AccountService.list_accounts(
        db,
        search=search,
        account_type=account_type,
        status=status_filter,
        label=label,
        skip=skip,
        limit=limit,
    )
    return AccountListResponse(total=total, items=[to_account_response(acc) for acc in items])


@router.get("/export")
def export_accounts(
    fmt: str = Query(default="csv", pattern="^(csv|xlsx|json)$"),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role(Role.VIEWER)),
):
    content, media_type, filename = AccountService.export_accounts(db, fmt=fmt)
    record_audit_log(
        db,
        principal=principal,
        action="account.export",
        target_type="account_fleet",
        details={"format": fmt},
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/import", response_model=ImportSummary)
async def import_accounts(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    content = await file.read()
    filename = (file.filename or "").lower()
    try:
        if filename.endswith(".csv"):
            summary = AccountService.import_csv(db, content)
        elif filename.endswith(".xlsx"):
            summary = AccountService.import_xlsx(db, content)
        elif filename.endswith(".json"):
            summary = AccountService.import_json(db, content)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported file type. Upload .csv, .xlsx, or .json",
            )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    record_audit_log(
        db,
        principal=principal,
        action="account.import",
        target_type="account_fleet",
        details={
            "filename": file.filename,
            "imported": summary.imported,
            "duplicates_skipped": summary.duplicates_skipped,
            "invalid_rows": summary.invalid_rows,
        },
    )
    return summary


@router.get("/{account_id}", response_model=AccountResponse)
def get_account(
    account_id: int,
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.VIEWER)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return to_account_response(account)


@router.patch("/{account_id}", response_model=AccountResponse)
def update_account(
    account_id: int,
    payload: AccountUpdate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    updated = AccountService.update_account(db, account, payload)
    record_audit_log(
        db,
        principal=principal,
        action="account.update",
        target_type="account",
        target_id=str(account.id),
        details=payload.model_dump(exclude_unset=True),
    )
    return to_account_response(updated)


@router.patch("/{account_id}/health", response_model=AccountResponse)
def update_account_health(
    account_id: int,
    payload: AccountHealthUpdate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role(Role.OPERATOR)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    updated = AccountService.update_health(db, account, payload)
    record_audit_log(
        db,
        principal=principal,
        action="account.health_update",
        target_type="account",
        target_id=str(account.id),
        details=payload.model_dump(),
    )
    return to_account_response(updated)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: int,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_role(Role.ADMIN)),
):
    account = AccountService.get_account(db, account_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    email = account.email
    AccountService.delete_account(db, account)
    record_audit_log(
        db,
        principal=principal,
        action="account.delete",
        target_type="account",
        target_id=str(account_id),
        details={"email": email},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
