"""열람 기록 (기획 T30, 보안 기준서 4절 "개인정보 열람 기록").

추가만 하고 고치거나 지우지 않는다.
"""

from dataclasses import replace

from app.access_logs.repository import AccessLogRepository
from app.access_logs.schemas import AccessEntry, AccessLogCreateData
from app.core.context import get_request_id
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
        """
        if entry.user_agent is not None:
            entry = replace(entry, user_agent=entry.user_agent[:_USER_AGENT_MAX_LENGTH])
        is_admin = entry.account.account_role == AccountRole.ADMIN
        await self.repository.create_access_log(
            AccessLogCreateData(
                entry=entry,
                actor_type=AuditActorType.ADMIN if is_admin else AuditActorType.USER,
                # 관리자는 소속 센터가 없다 (2026-12-17 결정).
                center_id=None if is_admin else entry.account.center_id,
                request_id=get_request_id(),
            )
        )
