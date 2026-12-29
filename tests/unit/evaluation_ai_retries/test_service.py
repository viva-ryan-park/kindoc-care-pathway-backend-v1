"""다시 요청할지 정하는 규칙."""

from datetime import UTC, datetime, timedelta

import pytest

from app.enums.evaluation_ai_retries import EvaluationAiRetryOutcome, EvaluationAiRetryStopReason
from app.evaluation_ai_retries.service import classify_outcome, find_next_step

_NOW = datetime(2026, 12, 30, 1, tzinfo=UTC)
_DEADLINE = _NOW + timedelta(hours=48)
_Outcome = EvaluationAiRetryOutcome
_Reason = EvaluationAiRetryStopReason


@pytest.mark.parametrize(
    ("fail_reasons", "outcome"),
    [
        ([], _Outcome.SUCCESS),
        ([None, None], _Outcome.SUCCESS),
        ([None, "out_of_range"], _Outcome.OUT_OF_RANGE),
        (["out_of_range", "ai_unresolved"], _Outcome.AI_UNRESOLVED),
        # 모르는 사유는 다시 요청하지 않는다
        (["unknown"], _Outcome.OUT_OF_RANGE),
    ],
)
def test_classify_outcome(fail_reasons: list[str | None], outcome: _Outcome) -> None:
    assert classify_outcome(fail_reasons) == outcome


def _next_step(
    outcome: _Outcome,
    attempt_count: int = 1,
    unresolved_count: int = 0,
    deadline_at: datetime = _DEADLINE,
) -> datetime | _Reason:
    return find_next_step(
        outcome,
        attempt_count=attempt_count,
        unresolved_count=unresolved_count,
        now=_NOW,
        deadline_at=deadline_at,
    )


@pytest.mark.parametrize("outcome", [_Outcome.SUCCESS, _Outcome.OUT_OF_RANGE])
def test_nothing_to_retry_is_completed(outcome: _Outcome) -> None:
    assert _next_step(outcome) == _Reason.COMPLETED


@pytest.mark.parametrize(
    ("attempt_count", "unresolved_count", "expected"),
    [
        (1, 1, _NOW + timedelta(minutes=30)),
        (9, 2, _NOW + timedelta(minutes=30)),
        (3, 3, _Reason.LIMIT),
        (10, 1, _Reason.LIMIT),
    ],
)
def test_unresolved_waits_30_minutes_up_to_three_responses(
    attempt_count: int, unresolved_count: int, expected: datetime | _Reason
) -> None:
    assert _next_step(_Outcome.AI_UNRESOLVED, attempt_count, unresolved_count) == expected


@pytest.mark.parametrize(
    ("attempt_count", "minutes"), [(1, 10), (2, 20), (3, 40), (6, 320), (7, 480), (9, 480)]
)
def test_processing_failure_doubles_delay_up_to_8_hours(attempt_count: int, minutes: int) -> None:
    # 판정하지 못한 응답 수는 처리 실패와 상관없다
    step = _next_step(_Outcome.PROCESSING_FAILED, attempt_count, unresolved_count=3)

    assert step == _NOW + timedelta(minutes=minutes)


def test_processing_failure_stops_at_tenth_attempt() -> None:
    assert _next_step(_Outcome.PROCESSING_FAILED, 10) == _Reason.LIMIT


def test_next_attempt_must_be_before_deadline() -> None:
    delay = timedelta(minutes=10)

    assert _next_step(_Outcome.PROCESSING_FAILED, deadline_at=_NOW + delay) == _Reason.DEADLINE
    assert _next_step(
        _Outcome.PROCESSING_FAILED, deadline_at=_NOW + delay + timedelta(seconds=1)
    ) == (_NOW + delay)
