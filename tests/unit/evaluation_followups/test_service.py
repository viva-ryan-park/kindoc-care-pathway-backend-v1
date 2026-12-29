"""유소견 안내 문구 고르기와 추적 주기·발송일 계산 단위 테스트."""

from datetime import date

import pytest

from app.db.models import EvaluationCenterDefaultText, EvaluationDefaultText
from app.enums.checkup_results import (
    EvaluationCycleSource,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationScheduleBlockReason,
    EvaluationSendDatePreset,
    EvaluationSendDateSource,
)
from app.evaluation_followups.service import (
    CyclePreset,
    SelectedGuide,
    SendPlan,
    find_schedule_block_reason,
    get_cycle_preset,
    get_earliest_send_date,
    get_from_today_presets,
    get_visit_date,
    plan_send_date,
    select_guide,
)

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_COLONOSCOPY, _ULTRASOUND = 501, 502


def _default_texts() -> list[EvaluationDefaultText]:
    return [
        EvaluationDefaultText(id=id_, small_checkup_id=small_checkup_id, level=level, text=text)
        for id_, small_checkup_id, level, text in (
            (101, None, _LOW, "정상 공통"),
            (102, None, _MEDIUM, "경계 공통"),
            (103, None, _HIGH, "질환의심 공통"),
            (104, _COLONOSCOPY, _MEDIUM, "대장내시경 경계"),
        )
    ]


def _center_text(
    id_: int, small_checkup_id: int, level: EvaluationLevel, text: str | None
) -> EvaluationCenterDefaultText:
    return EvaluationCenterDefaultText(
        id=id_, small_checkup_id=small_checkup_id, level=level, text=text
    )


@pytest.mark.parametrize(
    ("small_checkup_id", "level", "expected"),
    [
        (_COLONOSCOPY, _MEDIUM, SelectedGuide(104, None, "대장내시경 경계")),
        (_COLONOSCOPY, _HIGH, SelectedGuide(103, None, "질환의심 공통")),
        (_ULTRASOUND, _MEDIUM, SelectedGuide(102, None, "경계 공통")),
    ],
)
def test_checkup_text_comes_before_common_text(
    small_checkup_id: int, level: EvaluationLevel, expected: SelectedGuide
) -> None:
    guide = select_guide(small_checkup_id, level, _default_texts(), [])

    assert guide == expected
    assert guide.source == EvaluationRequiredTextSource.DEFAULT


def test_latest_center_text_comes_first() -> None:
    center_texts = [
        _center_text(305, _COLONOSCOPY, _MEDIUM, "나중 저장"),
        _center_text(301, _COLONOSCOPY, _MEDIUM, "먼저 저장"),
        _center_text(308, _COLONOSCOPY, _HIGH, "다른 등급"),
        _center_text(309, _ULTRASOUND, _MEDIUM, "다른 검사"),
    ]

    guide = select_guide(_COLONOSCOPY, _MEDIUM, _default_texts(), center_texts)

    assert guide == SelectedGuide(104, 305, "나중 저장")
    assert guide.source == EvaluationRequiredTextSource.CENTER_DEFAULT


def test_cleared_center_text_falls_back_to_default_text() -> None:
    center_texts = [
        _center_text(301, _COLONOSCOPY, _MEDIUM, "해제하기 전 문구"),
        _center_text(303, _COLONOSCOPY, _MEDIUM, None),
    ]

    guide = select_guide(_COLONOSCOPY, _MEDIUM, _default_texts(), center_texts)

    assert guide == SelectedGuide(104, None, "대장내시경 경계")


def test_missing_default_text_is_not_hidden_by_center_text() -> None:
    only_low = [row for row in _default_texts() if row.level == _LOW]
    center_texts = [_center_text(301, _COLONOSCOPY, _MEDIUM, "병원 문구")]

    assert select_guide(_COLONOSCOPY, _MEDIUM, only_low, center_texts) is None


@pytest.mark.parametrize(
    ("checkup_date", "cycle_months", "expected"),
    [
        (date(2026, 1, 31), 0, None),
        (date(2026, 11, 30), 1, date(2026, 12, 30)),
        # 그 달에 같은 날이 없으면 말일
        (date(2026, 1, 31), 3, date(2026, 4, 30)),
        (date(2026, 8, 31), 6, date(2027, 2, 28)),
        (date(2027, 8, 31), 6, date(2028, 2, 29)),
        (date(2028, 2, 29), 12, date(2029, 2, 28)),
        # 12월
        (date(2026, 9, 15), 3, date(2026, 12, 15)),
        (date(2026, 11, 15), 3, date(2027, 2, 15)),
    ],
)
def test_visit_date_adds_calendar_months(
    checkup_date: date, cycle_months: int, expected: date | None
) -> None:
    assert get_visit_date(checkup_date, cycle_months) == expected


@pytest.mark.parametrize(
    ("cycle_months", "expected"),
    [
        (0, CyclePreset(None, date(2026, 2, 3))),
        # 1개월은 다시 검사할 날이 멀어도 내일 보낸다
        (1, CyclePreset(date(2026, 2, 28), date(2026, 2, 3))),
        (3, CyclePreset(date(2026, 4, 30), date(2026, 4, 16))),
        (6, CyclePreset(date(2026, 7, 31), date(2026, 7, 17))),
        (9, CyclePreset(date(2026, 10, 31), date(2026, 10, 17))),
        (12, CyclePreset(date(2027, 1, 31), date(2026, 12, 17))),
    ],
)
def test_cycle_preset(cycle_months: int, expected: CyclePreset) -> None:
    assert get_cycle_preset(date(2026, 1, 31), cycle_months, date(2026, 2, 2)) == expected


def _plan(
    *,
    cycle_source: EvaluationCycleSource = EvaluationCycleSource.DEFAULT,
    custom_send_date: date | None = None,
    today: date = date(2026, 2, 2),
) -> SendPlan:
    return plan_send_date(
        checkup_date=date(2026, 1, 31),
        cycle_months=3,
        lead_days=14,
        cycle_source=cycle_source,
        custom_send_date=custom_send_date,
        today=today,
    )


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 4, 15), date(2026, 4, 16)),
        (date(2026, 4, 16), date(2026, 4, 17)),
        (date(2026, 6, 1), date(2026, 6, 2)),
    ],
)
def test_passed_cycle_send_date_becomes_tomorrow(today: date, expected: date) -> None:
    assert _plan(today=today).send_date == expected


def test_send_plan_uses_saved_lead_days() -> None:
    plan = plan_send_date(
        checkup_date=date(2026, 1, 31),
        cycle_months=3,
        lead_days=7,
        cycle_source=EvaluationCycleSource.DEFAULT,
        custom_send_date=None,
        today=date(2026, 2, 2),
    )

    assert plan.send_date == date(2026, 4, 23)


@pytest.mark.parametrize(
    ("cycle_source", "custom_send_date", "expected"),
    [
        (
            EvaluationCycleSource.DEFAULT,
            None,
            SendPlan(date(2026, 4, 16), EvaluationSendDateSource.DEFAULT_CYCLE),
        ),
        (
            EvaluationCycleSource.SELECTED,
            None,
            SendPlan(date(2026, 4, 16), EvaluationSendDateSource.SELECTED_CYCLE),
        ),
        # 계산한 날과 같아도 직접 지정이다
        (
            EvaluationCycleSource.SELECTED,
            date(2026, 4, 16),
            SendPlan(date(2026, 4, 16), EvaluationSendDateSource.CUSTOM),
        ),
        # 지난 날도 내일로 바꾸지 않는다
        (
            EvaluationCycleSource.DEFAULT,
            date(2026, 2, 1),
            SendPlan(date(2026, 2, 1), EvaluationSendDateSource.CUSTOM),
        ),
    ],
)
def test_send_plan_source(
    cycle_source: EvaluationCycleSource, custom_send_date: date | None, expected: SendPlan
) -> None:
    assert _plan(cycle_source=cycle_source, custom_send_date=custom_send_date) == expected


def test_from_today_presets() -> None:
    assert get_from_today_presets(date(2027, 1, 31)) == {
        EvaluationSendDatePreset.TOMORROW: date(2027, 2, 1),
        EvaluationSendDatePreset.TWO_WEEKS: date(2027, 2, 14),
        EvaluationSendDatePreset.ONE_MONTH: date(2027, 2, 28),
    }


# 앞 까닭이 뒤 까닭보다 먼저다
@pytest.mark.parametrize(
    ("is_reviewed", "is_already_sent", "is_claimed", "custom_send_date", "expected"),
    [
        (False, True, True, date(2026, 2, 1), EvaluationScheduleBlockReason.NOT_REVIEWED),
        (True, True, True, date(2026, 2, 1), EvaluationScheduleBlockReason.ALREADY_SENT),
        (True, False, True, date(2026, 2, 1), EvaluationScheduleBlockReason.SEND_RESULT_PENDING),
        (
            True,
            False,
            False,
            date(2026, 2, 1),
            EvaluationScheduleBlockReason.DATE_RESELECT_REQUIRED,
        ),
        # 가장 이른 발송일부터는 예약할 수 있다
        (True, False, False, date(2026, 2, 2), None),
        (True, False, False, None, None),
    ],
)
def test_schedule_block_reason(
    is_reviewed: bool,
    is_already_sent: bool,
    is_claimed: bool,
    custom_send_date: date | None,
    expected: EvaluationScheduleBlockReason | None,
) -> None:
    reason = find_schedule_block_reason(
        is_reviewed=is_reviewed,
        is_already_sent=is_already_sent,
        is_claimed=is_claimed,
        custom_send_date=custom_send_date,
        earliest_send_date=date(2026, 2, 2),
    )

    assert reason == expected


def test_get_earliest_send_date_is_tomorrow_unless_same_day_is_allowed() -> None:
    today = date(2026, 12, 31)

    assert get_earliest_send_date(today, allows_same_day=False) == date(2027, 1, 1)
    assert get_earliest_send_date(today, allows_same_day=True) == today
