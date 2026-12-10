from app.audit_logs.schemas import AuditLogCreateData
from app.db.models import AuditLog


class AuditLogRepository:
    """추가만 한다. 고치거나 지우는 메서드를 두지 않는다 (보안 준수 기준 AU-03)."""

    async def create_audit_log(self, data: AuditLogCreateData) -> AuditLog:
        entry = data.entry
        return await AuditLog.create(
            event=entry.event,
            reason=entry.reason,
            actor_account_id=entry.actor_account_id,
            target_account_id=entry.target_account_id,
            login_email=entry.login_email,
            ip_address=entry.ip_address,
            user_agent=entry.user_agent,
            request_id=data.request_id,
            occurred_at=data.occurred_at,
        )
