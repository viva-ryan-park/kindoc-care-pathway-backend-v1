"""감사 기록 (보안 준수 기준 AU-01~03, 요구사항 SFR-001·SFR-002 기록)."""

from datetime import UTC, datetime

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import AuditEntry, AuditLogCreateData
from app.core.context import get_request_id


class AuditLogService:
    def __init__(self, repository: AuditLogRepository) -> None:
        self.repository = repository

    async def record(self, entry: AuditEntry) -> None:
        """사건 하나를 남긴다. 저장에 실패하면 예외를 그대로 올려 요청도 실패시킨다.

        기록 없이 끝난 행동이 생기지 않게 한다 (UC-05). 성공 사건은 그 행동과 같은 트랜잭션
        안에서, 실패 사건은 예외를 던지기 직전에 트랜잭션 밖에서 부른다.
        """
        await self.repository.create_audit_log(
            AuditLogCreateData(
                entry=entry, request_id=get_request_id(), occurred_at=datetime.now(UTC)
            )
        )
