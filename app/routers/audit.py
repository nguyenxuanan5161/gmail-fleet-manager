"""Audit Log API endpoints (Module D)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models.audit import AuditLog
from app.schemas.analytics import AuditLogResponse
from app.security.permissions import Principal, Role, require_role

router = APIRouter(prefix="/api/v1/audit", tags=["Audit"])


@router.get("/logs", response_model=list[AuditLogResponse])
def list_audit_logs(
    action: str | None = Query(default=None),
    actor: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _principal: Principal = Depends(require_role(Role.ADMIN)),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action.ilike(f"%{action.strip()}%"))
    if actor:
        query = query.filter(AuditLog.actor == actor.strip())
    return query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).all()
