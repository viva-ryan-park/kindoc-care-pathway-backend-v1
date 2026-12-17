from app.access_logs.schemas import AccessLogCreateData
from app.db.models import AccessLog


class AccessLogRepository:
    async def create_access_log(self, data: AccessLogCreateData) -> None:
        entry = data.entry
        await AccessLog.create(
            account_id=entry.account.id,
            actor_type=data.actor_type,
            center_id=data.center_id,
            action=entry.action,
            checkup_result_id=entry.checkup_result_id,
            detail=entry.detail,
            ip_address=entry.ip_address,
            user_agent=entry.user_agent,
            request_id=data.request_id,
        )
