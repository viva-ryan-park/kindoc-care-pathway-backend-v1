"""감사 기록 (SFR-022). 추가만 하고 고치거나 지우지 않는다."""

from dataclasses import replace

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import AuditEntry, AuditLogCreateData
from app.core.context import get_request_id

# 브라우저 정보는 끝없이 길 수 있어 칸 길이(db/models/audit_logs.py)에 맞춰 자른다.
_USER_AGENT_MAX_LENGTH = 255


class AuditLogService:
    def __init__(self, repository: AuditLogRepository) -> None:
        self.repository = repository

    async def record(self, entry: AuditEntry) -> None:
        """사건 하나를 남긴다. 저장에 실패하면 예외를 그대로 올려 요청도 실패시킨다.

        기록 없이 끝난 행동이 생기지 않게 한다. 성공 사건은 그 행동과 같은 트랜잭션 안에서,
        실패 사건은 예외를 던지기 직전에 트랜잭션 밖에서 부른다.
        """
        if entry.user_agent is not None:
            entry = replace(entry, user_agent=entry.user_agent[:_USER_AGENT_MAX_LENGTH])
        await self.repository.create_audit_log(
            AuditLogCreateData(entry=entry, request_id=get_request_id())
        )
