from datetime import datetime

from app.access_logs.schemas import AccessLogCreateData, AccessReasonCreateData, AccessReasonData
from app.db.models import AccessLog, AccessReasonRecord, Account, CheckupResult


class AccessLogRepository:
    async def create_access_log(self, data: AccessLogCreateData) -> None:
        entry = data.entry
        reason = data.reason
        await AccessLog.create(
            account_id=entry.account.id,
            actor_type=data.actor_type,
            center_id=data.center_id,
            action=entry.action,
            checkup_result_id=entry.checkup_result_id,
            detail=entry.detail,
            reason_code=None if reason is None else reason.reason_code,
            reason_detail=None if reason is None else reason.reason_detail,
            ip_address=entry.ip_address,
            user_agent=entry.user_agent,
            request_id=data.request_id,
        )

    async def exists_checkup_result(self, checkup_result_id: int) -> bool:
        return await CheckupResult.exists(id=checkup_result_id)

    async def get_logged_in_at(self, account_id: int) -> datetime | None:
        """계정의 이번 로그인 시각 (읽기만 한다. 쓰는 것은 accounts 다)."""
        account = await Account.get_or_none(id=account_id).only("id", "logged_in_at")
        return None if account is None else account.logged_in_at

    async def create_access_reason(self, data: AccessReasonCreateData) -> None:
        await AccessReasonRecord.create(
            account_id=data.account_id,
            checkup_result_id=data.checkup_result_id,
            logged_in_at=data.logged_in_at,
            reason_code=data.reason.reason_code,
            reason_detail=data.reason.reason_detail,
        )

    async def get_latest_access_reason(
        self, account_id: int, checkup_result_id: int, logged_in_at: datetime
    ) -> AccessReasonData | None:
        """그 로그인에서 그 검진 결과에 등록한 가장 나중 사유. 없으면 None."""
        record = (
            await AccessReasonRecord.filter(
                account_id=account_id,
                checkup_result_id=checkup_result_id,
                logged_in_at=logged_in_at,
            )
            .order_by("-id")
            .first()
        )
        if record is None:
            return None
        return AccessReasonData(reason_code=record.reason_code, reason_detail=record.reason_detail)
