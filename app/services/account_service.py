"""Account Registry, Health Monitor, and Import/Export service (Modules A, E, F)."""

import csv
from datetime import datetime, timezone
import io
import json
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.models.account import Account, AccountLabel, AccountStatus, AccountType
from app.models.oauth import OAuthStatus
from app.schemas.account import (
    AccountCreate,
    AccountHealthUpdate,
    AccountResponse,
    AccountUpdate,
    ImportSummary,
)

# Strictly whitelisted export columns — NEVER export passwords, tokens, or cookies.
SAFE_EXPORT_COLUMNS = [
    "email",
    "type",
    "status",
    "display_name",
    "recovery_email",
    "two_fa_enabled",
    "workspace_domain",
    "labels",
    "created_at",
]


def _infer_account_type(email: str, provided_type: str | None = None) -> str:
    if provided_type:
        normalized = provided_type.strip().lower()
        if normalized in (AccountType.PERSONAL.value, AccountType.WORKSPACE.value):
            return normalized
    domain = email.split("@")[-1].lower()
    if domain in ("gmail.com", "googlemail.com"):
        return AccountType.PERSONAL.value
    return AccountType.WORKSPACE.value


def _normalize_status(provided_status: str | None) -> str:
    if not provided_status:
        return AccountStatus.PENDING.value
    cleaned = provided_status.strip().lower().replace(" ", "_")
    valid = {s.value for s in AccountStatus}
    return cleaned if cleaned in valid else AccountStatus.UNKNOWN.value


def to_account_response(account: Account) -> AccountResponse:
    """Serialize ORM Account into safe response DTO."""
    oauth_connected = (
        account.oauth_connection is not None
        and account.oauth_connection.status == OAuthStatus.CONNECTED.value
    )
    return AccountResponse(
        id=account.id,
        email=account.email,
        display_name=account.display_name,
        account_type=account.account_type,
        status=account.status,
        recovery_email=account.recovery_email,
        two_fa_enabled=account.two_fa_enabled,
        workspace_domain=account.workspace_domain,
        workspace_external_id=account.workspace_external_id,
        notes=account.notes,
        labels=sorted([lbl.name for lbl in account.labels]),
        oauth_connected=oauth_connected,
        last_health_check_at=account.last_health_check_at,
        last_error_category=account.last_error_category,
        last_error_message=account.last_error_message,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


class AccountService:
    """Business logic for managing the 100–500+ Gmail & Workspace fleet."""

    @staticmethod
    def create_account(db: Session, payload: AccountCreate) -> Account:
        existing = db.query(Account).filter(Account.email == payload.email).first()
        if existing:
            raise ValueError(f"Duplicate email: {payload.email}")

        domain = payload.email.split("@")[-1]
        workspace_domain = payload.workspace_domain
        if payload.account_type == AccountType.WORKSPACE and not workspace_domain:
            workspace_domain = domain

        account = Account(
            email=payload.email,
            display_name=payload.display_name,
            account_type=payload.account_type.value,
            status=payload.status.value,
            recovery_email=payload.recovery_email,
            two_fa_enabled=payload.two_fa_enabled,
            workspace_domain=workspace_domain,
            notes=payload.notes,
        )
        for label_name in sorted({lbl.strip().lower() for lbl in payload.labels if lbl.strip()}):
            account.labels.append(AccountLabel(name=label_name))

        db.add(account)
        db.commit()
        db.refresh(account)
        return account

    @staticmethod
    def get_account(db: Session, account_id: int) -> Account | None:
        return (
            db.query(Account)
            .options(selectinload(Account.labels), selectinload(Account.oauth_connection))
            .filter(Account.id == account_id)
            .first()
        )

    @staticmethod
    def get_account_by_email(db: Session, email: str) -> Account | None:
        return (
            db.query(Account)
            .options(selectinload(Account.labels), selectinload(Account.oauth_connection))
            .filter(Account.email == email.strip().lower())
            .first()
        )

    @staticmethod
    def list_accounts(
        db: Session,
        *,
        search: str | None = None,
        account_type: AccountType | None = None,
        status: AccountStatus | None = None,
        label: str | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[int, list[Account]]:
        query = db.query(Account).options(
            selectinload(Account.labels), selectinload(Account.oauth_connection)
        )
        if search:
            pattern = f"%{search.strip().lower()}%"
            query = query.filter(
                or_(
                    func.lower(Account.email).like(pattern),
                    func.lower(func.coalesce(Account.display_name, "")).like(pattern),
                    func.lower(func.coalesce(Account.notes, "")).like(pattern),
                )
            )
        if account_type:
            query = query.filter(Account.account_type == account_type.value)
        if status:
            query = query.filter(Account.status == status.value)
        if label:
            query = query.join(Account.labels).filter(AccountLabel.name == label.strip().lower())

        total = query.count()
        items = query.order_by(Account.created_at.desc(), Account.id.desc()).offset(skip).limit(limit).all()
        return total, items

    @staticmethod
    def update_account(db: Session, account: Account, payload: AccountUpdate) -> Account:
        data = payload.model_dump(exclude_unset=True)
        labels = data.pop("labels", None)

        for field, value in data.items():
            if isinstance(value, (AccountType, AccountStatus)):
                setattr(account, field, value.value)
            else:
                setattr(account, field, value)

        if labels is not None:
            account.labels.clear()
            db.flush()
            for label_name in sorted({lbl.strip().lower() for lbl in labels if lbl.strip()}):
                account.labels.append(AccountLabel(name=label_name))

        db.commit()
        db.refresh(account)
        return account

    @staticmethod
    def delete_account(db: Session, account: Account) -> None:
        db.delete(account)
        db.commit()

    @staticmethod
    def update_health(db: Session, account: Account, payload: AccountHealthUpdate) -> Account:
        """Update account health while distinguishing network/auth errors from account locks."""
        account.last_health_check_at = datetime.now(timezone.utc)
        account.last_error_category = payload.error_category
        account.last_error_message = payload.error_message

        # Never treat transient network/rate-limit errors as a suspended account
        if payload.error_category in ("network_error", "rate_limit"):
            if account.status == AccountStatus.ACTIVE.value:
                # Preserve active state on transient errors
                pass
        else:
            account.status = payload.status.value

        db.commit()
        db.refresh(account)
        return account

    @staticmethod
    def import_rows(db: Session, rows: list[dict[str, str]]) -> ImportSummary:
        """Bulk import accounts with duplicate detection and validation."""
        imported = 0
        duplicates = 0
        invalid = 0
        errors: list[str] = []

        existing_emails = {row[0] for row in db.query(Account.email).all()}

        for idx, raw_row in enumerate(rows, start=1):
            row = {str(k).strip().lower(): ("" if v is None else str(v).strip()) for k, v in raw_row.items() if k}
            email = row.get("email", "").lower()
            if not email or "@" not in email or "." not in email.split("@")[-1]:
                invalid += 1
                errors.append(f"Row {idx}: invalid email '{email}'")
                continue

            if email in existing_emails:
                duplicates += 1
                continue

            acc_type = _infer_account_type(email, row.get("type") or row.get("account_type"))
            acc_status = _normalize_status(row.get("status"))
            two_fa = row.get("two_fa_enabled", "").lower() in ("true", "1", "yes")
            workspace_domain = row.get("workspace_domain") or (
                email.split("@")[-1] if acc_type == AccountType.WORKSPACE.value else None
            )

            account = Account(
                email=email,
                display_name=row.get("display_name") or None,
                account_type=acc_type,
                status=acc_status,
                recovery_email=row.get("recovery_email") or None,
                two_fa_enabled=two_fa,
                workspace_domain=workspace_domain,
                notes=row.get("notes") or None,
            )

            raw_labels = row.get("labels", "")
            if raw_labels:
                for lbl in sorted({x.strip().lower() for x in raw_labels.replace(";", ",").split(",") if x.strip()}):
                    account.labels.append(AccountLabel(name=lbl))

            db.add(account)
            existing_emails.add(email)
            imported += 1

        db.commit()
        return ImportSummary(
            imported=imported,
            duplicates_skipped=duplicates,
            invalid_rows=invalid,
            errors=errors[:25],
        )

    @classmethod
    def import_csv(cls, db: Session, content: bytes) -> ImportSummary:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        return cls.import_rows(db, list(reader))

    @classmethod
    def import_xlsx(cls, db: Session, content: bytes) -> ImportSummary:
        wb = load_workbook(filename=io.BytesIO(content), read_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        try:
            headers = [str(h).strip() if h is not None else "" for h in next(rows_iter)]
        except StopIteration:
            return ImportSummary(imported=0, duplicates_skipped=0, invalid_rows=0)

        rows: list[dict[str, str]] = []
        for values in rows_iter:
            if not any(values):
                continue
            rows.append({headers[i]: ("" if v is None else str(v)) for i, v in enumerate(values) if i < len(headers)})
        return cls.import_rows(db, rows)

    @classmethod
    def import_json(cls, db: Session, content: bytes) -> ImportSummary:
        data = json.loads(content.decode("utf-8"))
        if not isinstance(data, list):
            raise ValueError("JSON import payload must be a list of account objects")
        return cls.import_rows(db, data)

    @staticmethod
    def _serialize_export_row(account: Account) -> dict[str, str | bool]:
        return {
            "email": account.email,
            "type": account.account_type,
            "status": account.status,
            "display_name": account.display_name or "",
            "recovery_email": account.recovery_email or "",
            "two_fa_enabled": account.two_fa_enabled,
            "workspace_domain": account.workspace_domain or "",
            "labels": ",".join(sorted([lbl.name for lbl in account.labels])),
            "created_at": account.created_at.isoformat() if account.created_at else "",
        }

    @classmethod
    def export_accounts(cls, db: Session, fmt: str = "csv") -> tuple[bytes, str, str]:
        """Export non-sensitive account registry data in CSV, XLSX, or JSON."""
        accounts = (
            db.query(Account)
            .options(selectinload(Account.labels))
            .order_by(Account.id.asc())
            .all()
        )
        rows = [cls._serialize_export_row(acc) for acc in accounts]
        fmt_lower = fmt.strip().lower()

        if fmt_lower == "csv":
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=SAFE_EXPORT_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
            return buffer.getvalue().encode("utf-8"), "text/csv", "accounts_export.csv"

        if fmt_lower == "json":
            return (
                json.dumps(rows, indent=2, ensure_ascii=False).encode("utf-8"),
                "application/json",
                "accounts_export.json",
            )

        if fmt_lower == "xlsx":
            wb = Workbook()
            ws = wb.active
            ws.title = "Accounts"
            ws.append(SAFE_EXPORT_COLUMNS)
            for row in rows:
                ws.append([row[col] for col in SAFE_EXPORT_COLUMNS])
            out = io.BytesIO()
            wb.save(out)
            return (
                out.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "accounts_export.xlsx",
            )

        raise ValueError(f"Unsupported export format: {fmt}. Use csv, xlsx, or json.")
