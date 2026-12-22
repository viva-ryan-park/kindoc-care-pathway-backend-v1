"""열람 기록 (기획 T30, 보안 기준서 4절 "개인정보 열람 기록").

추가만 하고 고치거나 지우지 않는다.
"""

from dataclasses import replace

from app.access_logs.exceptions import AccessReasonRequiredError, CheckupResultNotFoundError
from app.access_logs.repository import AccessLogRepository
from app.access_logs.schemas import (
    AccessAccount,
    AccessEntry,
    AccessLogCreateData,
    AccessReasonCreateData,
    AccessReasonCreateRequest,
    AccessReasonData,
)
from app.core.context import get_request_id
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType

# 브라우저 정보는 끝없이 길 수 있어 칸 길이(db/models/access_logs.py)에 맞춰 자른다.
_USER_AGENT_MAX_LENGTH = 255


class AccessLogService:
    def __init__(self, repository: AccessLogRepository) -> None:
        self.repository = repository

    async def record(self, entry: AccessEntry) -> None:
        """열람 하나를 남긴다. 조회에 성공한 뒤 응답하기 전에 부른다.

        저장에 실패하면 예외를 그대로 올려 요청도 실패시킨다. 기록 없이 본 일이 생기지 않게 한다.

        관리자의 상세 열람(VIEW)은 이번 로그인에 그 검진 결과로 등록한 열람 사유를 함께 남긴다.
        사유가 없으면 AccessReasonRequiredError (403) 로 막는다. 상세를 보여 주는 곳은 모두
        VIEW 를 남기므로, 여기서 막으면 사유 없이 상세를 볼 수 없다.
        """
        if entry.user_agent is not None:
            entry = replace(entry, user_agent=entry.user_agent[:_USER_AGENT_MAX_LENGTH])
        is_admin = entry.account.account_role == AccountRole.ADMIN
        reason = None
        if is_admin and entry.action == AccessAction.VIEW:
            reason = await self._get_reason(entry)
        await self.repository.create_access_log(
            AccessLogCreateData(
                entry=entry,
                actor_type=AuditActorType.ADMIN if is_admin else AuditActorType.USER,
                # 관리자는 소속 센터가 없다 (2026-12-17 결정).
                center_id=None if is_admin else entry.account.center_id,
                request_id=get_request_id(),
                reason=reason,
            )
        )

    async def register_reason(
        self,
        checkup_result_id: int,
        request: AccessReasonCreateRequest,
        account: AccessAccount,
    ) -> None:
        """관리자의 열람 사유를 남긴다. 그 검진 결과를 이번 로그인 동안 열 수 있다.

        다시 로그인하면 다시 등록해야 한다. 같은 로그인에서 다시 등록하면 나중 것을 쓴다.

        - 없는 검진 결과: CheckupResultNotFoundError (404)
        """
        if not await self.repository.exists_checkup_result(checkup_result_id):
            raise CheckupResultNotFoundError()
        logged_in_at = await self.repository.get_logged_in_at(account.id)
        if logged_in_at is None:
            # 로그인해야 부를 수 있어 생기지 않는다. 생기면 사유를 쓸 수 없으니 막는다.
            raise AccessReasonRequiredError()
        await self.repository.create_access_reason(
            AccessReasonCreateData(
                account_id=account.id,
                checkup_result_id=checkup_result_id,
                logged_in_at=logged_in_at,
                reason=AccessReasonData(
                    reason_code=request.reason_code, reason_detail=request.reason_detail
                ),
            )
        )

    async def _get_reason(self, entry: AccessEntry) -> AccessReasonData:
        logged_in_at = await self.repository.get_logged_in_at(entry.account.id)
        reason = (
            None
            if logged_in_at is None or entry.checkup_result_id is None
            else await self.repository.get_latest_access_reason(
                entry.account.id, entry.checkup_result_id, logged_in_at
            )
        )
        if reason is None:
            raise AccessReasonRequiredError()
        return reason
