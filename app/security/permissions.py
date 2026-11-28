"""Role-Based Access Control (RBAC) and audit log recording."""

from dataclasses import dataclass
from enum import Enum
import json
from typing import Any
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.audit import AuditLog


class Role(str, Enum):
    """Administrative roles ordered by privilege."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


ROLE_HIERARCHY: dict[Role, int] = {
    Role.VIEWER: 1,
    Role.OPERATOR: 2,
    Role.ADMIN: 3,
}


@dataclass(frozen=True)
class Principal:
    """Authenticated caller identity."""

    actor: str
    role: Role


def get_current_principal(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> Principal:
    """Resolve the caller's role from X-API-Key header.

    In production, replace or augment with OIDC/JWT identity verification.
    """
    settings = get_settings()
    if not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header",
        )
    if x_api_key == settings.admin_api_key:
        return Principal(actor="admin", role=Role.ADMIN)
    if x_api_key == settings.operator_api_key:
        return Principal(actor="operator", role=Role.OPERATOR)
    if x_api_key == settings.viewer_api_key:
        return Principal(actor="viewer", role=Role.VIEWER)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Invalid API key",
    )


def require_role(min_role: Role):
    """FastAPI dependency enforcing a minimum RBAC role."""

    def _checker(principal: Principal = Depends(get_current_principal)) -> Principal:
        if ROLE_HIERARCHY[principal.role] < ROLE_HIERARCHY[min_role]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role '{min_role.value}' or higher",
            )
        return principal

    return _checker


def record_audit_log(
    db: Session,
    *,
    principal: Principal,
    action: str,
    target_type: str,
    target_id: str | None = None,
    status_value: str = "success",
    details: dict[str, Any] | str | None = None,
) -> AuditLog:
    """Persist an administrative audit log entry (never store secrets in details)."""
    serialized = json.dumps(details, default=str) if isinstance(details, dict) else details
    entry = AuditLog(
        actor=principal.actor,
        actor_role=principal.role.value,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        status=status_value,
        details=serialized,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
