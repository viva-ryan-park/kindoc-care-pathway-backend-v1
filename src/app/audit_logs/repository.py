from app.audit_logs.schemas import AuditLogCreateData
from app.db.models import AuditLog


class AuditLogRepository:
    async def create_audit_log(self, data: AuditLogCreateData) -> None:
        entry = data.entry
        await AuditLog.create(
            actor_account_id=entry.actor.account_id,
            actor_name=entry.actor.name,
            actor_type=entry.actor.actor_type,
            center_id=entry.actor.center_id,
            action=entry.action,
            target_type=entry.target_type,
            target_id=entry.target_id,
            before_value=entry.before_value,
            after_value=entry.after_value,
            reason=entry.reason,
            login_email=entry.login_email,
            ip_address=entry.ip_address,
            user_agent=entry.user_agent,
            request_id=data.request_id,
        )
