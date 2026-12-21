"""Audit logging in its own session so a reject survives the caller's rollback."""
from ..core.db import SessionLocal
from ..models import AuditLog


def write_audit(user_id: str | None, tool: str, decision: str, reason: str, detail: dict | None = None) -> None:
    with SessionLocal() as s:
        s.add(AuditLog(user_id=user_id, tool=tool, decision=decision, reason=reason, detail=detail or {}))
        s.commit()
