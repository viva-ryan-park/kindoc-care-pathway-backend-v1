"""유소견 검사 하나의 발송 상태와 이벤트 계산 단위 테스트."""

from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.db.models import CheckupResultEvaluationSendSchedule, CheckupResultEvaluationState
from app.enums.checkup_results import (
    EvaluationCancelReason,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendStatus,
)
from app.evaluation_states.schemas import EvaluationEventData, EvaluationSendFields
from app.evaluation_states.service import build_send_event, derive_send_fields

_Send = EvaluationItemSendStatus
_Status = EvaluationSendStatus
_HIGH = EvaluationLevel.HIGH
_DAY, _NEXT_DAY = date(2026, 12, 24), date(2026, 12, 25)
_BEFORE = datetime(2026, 12, 1, tzinfo=UTC)
_CLASSIFIED = datetime(2026, 12, 2, tzinfo=UTC)
_AFTER = datetime(2026, 12, 3, tzinfo=UTC)


def _state(
    send_status: EvaluationItemSendStatus = _Send.NONE, **fields: Any
) -> CheckupResultEvaluationState:
    values: dict[str, Any] = {"review_status": EvaluationReviewStatus.CONFIRMED, "send_round": 0}
    return CheckupResultEvaluationState(
        dispatch_id=1, small_checkup_id=2, send_status=send_status, **(values | fields)
    )


def _schedule(
    status: EvaluationSendStatus,
    *,
    created_at: datetime = _AFTER,
    level: EvaluationLevel | None = None,
) -> CheckupResultEvaluationSendSchedule:
    schedule = CheckupResultEvaluationSendSchedule(
        dispatch_id=1, small_checkup_id=2, send_date=_DAY, status=status, level=level
    )
    schedule.created_at = created_at
    return schedule


@pytest.mark.parametrize(
    ("status", "send_status"),
    [
        (_Status.RESERVED, _Send.SCHEDULED),
        (_Status.SUCCESS, _Send.SENT),
        (_Status.FAIL, _Send.FAILED),
        (_Status.FAIL_RETRY, _Send.FAILED),
        (_Status.CANCEL, _Send.CANCELED),
    ],
)
def test_latest_schedule_decides_send_status(
    status: EvaluationSendStatus, send_status: EvaluationItemSendStatus
) -> None:
    fields = derive_send_fields(_state(), [_schedule(_Status.CANCEL), _schedule(status)], _HIGH)

    assert (fields.send_status, fields.send_date) == (send_status, _DAY)


def test_pending_item_is_unscheduled() -> None:
    state = _state(review_status=EvaluationReviewStatus.PENDING)

    fields = derive_send_fields(state, [_schedule(_Status.RESERVED)], _HIGH)

    assert (fields.send_status, fields.send_date) == (_Send.NONE, None)


def test_schedules_before_classification_count_only_in_round() -> None:
    schedules = [_schedule(_Status.SUCCESS, created_at=_BEFORE, level=EvaluationLevel.LOW)]

    fields = derive_send_fields(_state(), schedules, _HIGH, classified_at=_CLASSIFIED)

    assert (fields.send_status, fields.send_date) == (_Send.NONE, None)
    # 보낼 때 남긴 등급을 쓴다
    assert (fields.send_round, fields.sent_level) == (1, EvaluationLevel.LOW)


def test_sent_level_changes_only_with_new_success() -> None:
    schedules = [_schedule(_Status.SUCCESS)]

    first = derive_send_fields(_state(), schedules, _HIGH)
    again = derive_send_fields(
        _state(send_round=1, sent_level=EvaluationLevel.LOW), schedules, _HIGH
    )

    # 예약 줄에 등급이 없으면 지금 등급이다
    assert first.sent_level == _HIGH
    assert again.sent_level == EvaluationLevel.LOW


@pytest.mark.parametrize(
    ("before", "stored_reason", "reason", "expected"),
    [
        (
            _Send.SCHEDULED,
            None,
            EvaluationCancelReason.RECLASSIFY,
            (_Send.CANCELED, _DAY, EvaluationCancelReason.RECLASSIFY),
        ),
        # 이미 취소된 검사의 까닭은 바꾸지 않는다
        (
            _Send.CANCELED,
            EvaluationCancelReason.DIRECT,
            EvaluationCancelReason.RECLASSIFY,
            (_Send.CANCELED, _DAY, EvaluationCancelReason.DIRECT),
        ),
        # 판정을 바꿔 취소하면 새로 예약해야 한다
        (
            _Send.SCHEDULED,
            None,
            EvaluationCancelReason.JUDGMENT_CHANGE,
            (_Send.NONE, None, EvaluationCancelReason.JUDGMENT_CHANGE),
        ),
    ],
)
def test_cancel_reason(
    before: EvaluationItemSendStatus,
    stored_reason: EvaluationCancelReason | None,
    reason: EvaluationCancelReason,
    expected: tuple[EvaluationItemSendStatus, date | None, EvaluationCancelReason],
) -> None:
    fields = derive_send_fields(
        _state(before, cancel_reason=stored_reason),
        [_schedule(_Status.CANCEL)],
        _HIGH,
        cancel_reason=reason,
    )

    assert (fields.send_status, fields.send_date, fields.cancel_reason) == expected


def _fields(send_status: EvaluationItemSendStatus, **values: Any) -> EvaluationSendFields:
    defaults: dict[str, Any] = {
        "send_date": _DAY,
        "send_round": 0,
        "sent_level": None,
        "cancel_reason": None,
    }
    return EvaluationSendFields(send_status=send_status, **(defaults | values))


# 모델은 테스트 안에서 만든다. 모으는 때에는 DB 설정이 아직 없다
@pytest.mark.parametrize(
    ("before", "after", "event_type", "detail"),
    [
        (
            (_Send.SCHEDULED, {"send_date": _DAY, "send_round": 1}),
            _fields(_Send.SENT, send_round=2, sent_level=_HIGH),
            EvaluationEventType.SENT,
            {"round": 2, "level": "HIGH"},
        ),
        (
            (_Send.CANCELED, {"send_date": _DAY, "send_round": 1}),
            _fields(_Send.SCHEDULED, send_round=1),
            EvaluationEventType.SCHEDULED,
            {"send_date": "2026-12-24", "round": 2},
        ),
        (
            (_Send.SCHEDULED, {"send_date": _DAY}),
            _fields(_Send.SCHEDULED, send_date=_NEXT_DAY),
            EvaluationEventType.RESCHEDULED,
            {"from_date": "2026-12-24", "to_date": "2026-12-25"},
        ),
        (
            (_Send.SCHEDULED, {"send_date": _DAY}),
            _fields(_Send.FAILED),
            EvaluationEventType.SEND_FAILED,
            {"send_date": "2026-12-24"},
        ),
        (
            (_Send.SCHEDULED, {"send_date": _DAY}),
            _fields(
                _Send.NONE,
                send_date=None,
                cancel_reason=EvaluationCancelReason.JUDGMENT_CHANGE,
            ),
            EvaluationEventType.CANCELED,
            {"send_date": "2026-12-24", "reason": "JUDGMENT_CHANGE"},
        ),
    ],
)
def test_send_event(
    before: tuple[EvaluationItemSendStatus, dict[str, Any]],
    after: EvaluationSendFields,
    event_type: EvaluationEventType,
    detail: dict[str, Any],
) -> None:
    assert build_send_event(_state(before[0], **before[1]), after, 7) == EvaluationEventData(
        event_type, small_checkup_id=2, account_id=7, detail=detail
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        # 발송일이 그대로다
        ((_Send.SCHEDULED, {"send_date": _DAY}), _fields(_Send.SCHEDULED)),
        ((_Send.SENT, {"send_date": _DAY}), _fields(_Send.SENT, send_date=_NEXT_DAY)),
        # 다시 분류해 미예약으로 돌아갔다
        ((_Send.SENT, {"send_date": _DAY}), _fields(_Send.NONE, send_date=None)),
    ],
)
def test_no_send_event(
    before: tuple[EvaluationItemSendStatus, dict[str, Any]], after: EvaluationSendFields
) -> None:
    assert build_send_event(_state(before[0], **before[1]), after, None) is None
