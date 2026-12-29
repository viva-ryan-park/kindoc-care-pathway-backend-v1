"""유소견 검사별 상태와 이벤트를 저장할 때 쓰는 값."""

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.enums.checkup_results import (
    EvaluationCancelReason,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
)


@dataclass(frozen=True)
class EvaluationSendFields:
    """검사 하나의 발송 상태 값."""

    send_status: EvaluationItemSendStatus
    send_date: date | None
    send_round: int
    sent_level: EvaluationLevel | None
    cancel_reason: EvaluationCancelReason | None


@dataclass(frozen=True)
class EvaluationEventData:
    """이벤트 한 줄. 검사항목이 없으면 수검자 단위, 계정이 없으면 시스템 처리다."""

    event_type: EvaluationEventType
    small_checkup_id: int | None = None
    account_id: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)
