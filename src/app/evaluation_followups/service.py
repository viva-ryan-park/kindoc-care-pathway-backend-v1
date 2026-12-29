"""유소견 검사별 안내 문구 고르기와 추적 주기·발송일 계산.

DB 를 읽지 않고 받은 값만으로 계산한다. today 는 모두 KST 날짜다.
"""

from calendar import monthrange
from collections.abc import Iterable
from datetime import date, timedelta
from typing import NamedTuple

from app.db.models import EvaluationCenterDefaultText, EvaluationDefaultText
from app.enums.checkup_results import (
    EvaluationCycleSource,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationScheduleBlockReason,
    EvaluationSendDatePreset,
    EvaluationSendDateSource,
)

# 고를 수 있는 추적 주기(개월)와 다시 검사할 날보다 먼저 보내는 일수. 0 은 즉시다
LEAD_DAYS_BY_CYCLE_MONTHS = {0: 0, 1: 0, 3: 14, 6: 14, 9: 14, 12: 45}
# 이 주기까지는 결과를 등록하기 전에 다시 검사할 날이 지나는 일이 많아 내일 보낸다
_NEXT_DAY_MAX_CYCLE_MONTHS = 1


class SelectedGuide(NamedTuple):
    """고른 안내 문구와 원본. 병원 기본 문구를 쓰지 않으면 center_default_text_id 가 없다."""

    default_text_id: int
    center_default_text_id: int | None
    text: str

    @property
    def source(self) -> EvaluationRequiredTextSource:
        if self.center_default_text_id is None:
            return EvaluationRequiredTextSource.DEFAULT
        return EvaluationRequiredTextSource.CENTER_DEFAULT


class SendPlan(NamedTuple):
    """지금 예약하면 잡히는 발송일과 그 날을 정한 방법."""

    send_date: date
    source: EvaluationSendDateSource


class CyclePreset(NamedTuple):
    """추적 주기를 고르면 잡히는 날. 즉시는 다시 검사할 날이 없다."""

    visit_date: date | None
    send_date: date


def select_guide(
    small_checkup_id: int,
    level: EvaluationLevel,
    default_texts: Iterable[EvaluationDefaultText],
    center_default_texts: Iterable[EvaluationCenterDefaultText],
) -> SelectedGuide | None:
    """병원 기본 문구 → 검사 전용 문구 → 공통 문구 순으로 고른다.

    default_texts 는 한 버전, center_default_texts 는 한 센터의 줄만 받는다.
    맞는 시스템 문구가 없으면 None 이다. 기준 데이터가 잘못된 것이라 병원 문구로 가리지 않는다.
    """
    text_by_checkup = {row.small_checkup_id: row for row in default_texts if row.level == level}
    default = text_by_checkup.get(small_checkup_id) or text_by_checkup.get(None)
    if default is None:
        return None

    center = latest_center_default_text(small_checkup_id, level, center_default_texts)
    if center is None or center.text is None:
        return SelectedGuide(default.id, None, default.text)
    return SelectedGuide(default.id, center.id, center.text)


def latest_center_default_text(
    small_checkup_id: int,
    level: EvaluationLevel,
    center_default_texts: Iterable[EvaluationCenterDefaultText],
) -> EvaluationCenterDefaultText | None:
    """병원이 이 검사와 등급에 마지막으로 저장한 줄.

    해제한 줄(text 가 비어 있음)도 그대로 준다. 먼저 거르면 해제하기 전 문구가 되살아난다.
    """
    return max(
        (
            row
            for row in center_default_texts
            if row.small_checkup_id == small_checkup_id and row.level == level
        ),
        key=lambda row: row.id,
        default=None,
    )


def plan_send_date(
    *,
    checkup_date: date,
    cycle_months: int,
    lead_days: int,
    cycle_source: EvaluationCycleSource,
    custom_send_date: date | None,
    today: date,
) -> SendPlan:
    """추적 설정으로 발송일을 정한다.

    직접 지정한 날은 지났어도 그대로 둔다. 다시 고르게 할지는 find_schedule_block_reason 이
    정한다.
    """
    if custom_send_date is not None:
        return SendPlan(custom_send_date, EvaluationSendDateSource.CUSTOM)
    source = (
        EvaluationSendDateSource.SELECTED_CYCLE
        if cycle_source == EvaluationCycleSource.SELECTED
        else EvaluationSendDateSource.DEFAULT_CYCLE
    )
    return SendPlan(_cycle_send_date(checkup_date, cycle_months, lead_days, today), source)


def get_visit_date(checkup_date: date, cycle_months: int) -> date | None:
    """다시 검사할 날. 즉시(0)는 없다."""
    return _add_months(checkup_date, cycle_months) if cycle_months else None


def get_cycle_preset(checkup_date: date, cycle_months: int, today: date) -> CyclePreset:
    """이 추적 주기를 고르면 잡히는 날."""
    lead_days = LEAD_DAYS_BY_CYCLE_MONTHS[cycle_months]
    return CyclePreset(
        visit_date=get_visit_date(checkup_date, cycle_months),
        send_date=_cycle_send_date(checkup_date, cycle_months, lead_days, today),
    )


def get_from_today_presets(today: date) -> dict[EvaluationSendDatePreset, date]:
    """오늘부터 세는 발송일 선택지."""
    return {
        EvaluationSendDatePreset.TOMORROW: today + timedelta(days=1),
        EvaluationSendDatePreset.TWO_WEEKS: today + timedelta(weeks=2),
        EvaluationSendDatePreset.ONE_MONTH: _add_months(today, 1),
    }


def get_earliest_send_date(today: date, *, allows_same_day: bool) -> date:
    """고를 수 있는 가장 이른 발송일."""
    return today if allows_same_day else today + timedelta(days=1)


def find_schedule_block_reason(
    *,
    is_reviewed: bool,
    is_already_sent: bool,
    is_claimed: bool,
    custom_send_date: date | None,
    earliest_send_date: date,
) -> EvaluationScheduleBlockReason | None:
    """지금 예약하거나 발송일을 바꿀 수 없는 까닭. 할 수 있으면 None.

    날짜를 다시 골라도 풀리지 않는 까닭을 먼저 알린다.
    """
    if not is_reviewed:
        return EvaluationScheduleBlockReason.NOT_REVIEWED
    if is_already_sent:
        return EvaluationScheduleBlockReason.ALREADY_SENT
    if is_claimed:
        return EvaluationScheduleBlockReason.SEND_RESULT_PENDING
    if custom_send_date is not None and custom_send_date < earliest_send_date:
        return EvaluationScheduleBlockReason.DATE_RESELECT_REQUIRED
    return None


def _cycle_send_date(checkup_date: date, cycle_months: int, lead_days: int, today: date) -> date:
    """추적 주기로 계산한 발송일. 가장 이른 날은 내일이다."""
    tomorrow = today + timedelta(days=1)
    if cycle_months <= _NEXT_DAY_MAX_CYCLE_MONTHS:
        return tomorrow
    return max(tomorrow, _add_months(checkup_date, cycle_months) - timedelta(days=lead_days))


def _add_months(day: date, months: int) -> date:
    """달력으로 개월 수를 더한다. 그 달에 같은 날이 없으면 말일이다."""
    years, month_index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month_index + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))
