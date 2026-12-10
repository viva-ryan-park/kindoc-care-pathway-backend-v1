from dataclasses import dataclass
from datetime import datetime

from app.enums.audit_logs import AuditEvent, AuditReason


@dataclass(frozen=True)
class AuditEntry:
    """다른 도메인 service → AuditLogService 전달용. 남길 사건 하나.

    비밀번호·토큰·쿠키 값을 넣지 않는다 (AU-02). 계정은 번호로 남긴다.
    """

    event: AuditEvent
    reason: AuditReason | None = None
    actor_account_id: int | None = None
    target_account_id: int | None = None
    login_email: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None


@dataclass(frozen=True)
class AuditLogCreateData:
    """service → repository 전달용."""

    entry: AuditEntry
    request_id: str | None
    occurred_at: datetime
