"""유소견 검사별 안내 문구와 추적 주기·발송일.

EvaluationFollowupService 가 확정한 검사의 안내와 추적 설정을 저장한다. 나머지 함수는 DB 를 읽지
않고 받은 값만으로 계산한다. today 는 모두 KST 날짜다.
"""

from calendar import monthrange
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, NamedTuple

from app.db.models import (
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    EvaluationCenterDefaultText,
    EvaluationCycle,
    EvaluationDefaultText,
)
from app.enums.checkup_results import (
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationScheduleBlockReason,
    EvaluationScheduleRejectReason,
    EvaluationSendDatePreset,
    EvaluationSendDateSource,
)
from app.evaluation_followups.repository import EvaluationFollowupRepository
from app.evaluation_states.schemas import EvaluationEventData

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


class ScheduleChoice(NamedTuple):
    """예약하면서 고른 발송일. cycle_months 가 없으면 날을 직접 지정한 것이다."""

    send_date: date
    cycle_months: int | None


class CyclePreset(NamedTuple):
    """추적 주기를 고르면 잡히는 날. 즉시는 다시 검사할 날이 없다."""

    visit_date: date | None
    send_date: date


@dataclass(frozen=True)
class EvaluationStandards:
    """안내 문구와 추적 주기의 지금 기준."""

    # 쓰고 있는 한 버전
    default_texts: list[EvaluationDefaultText]
    # 한 센터가 검사와 등급마다 마지막으로 저장한 줄
    center_default_texts: list[EvaluationCenterDefaultText]
    cycles: dict[tuple[int, EvaluationLevel], EvaluationCycle]

    def has_standard(self, small_checkup_id: int, level: EvaluationLevel) -> bool:
        """이 검사와 등급을 확정할 때 쓸 시스템 기본 문구와 주기가 모두 있는지."""
        return (small_checkup_id, level) in self.cycles and select_guide(
            small_checkup_id, level, self.default_texts, []
        ) is not None


@dataclass(frozen=True)
class SeenTexts:
    """화면이 본 문구. 번호로 찾은 줄이다."""

    default_texts: dict[int, EvaluationDefaultText]
    center_default_texts: dict[int, EvaluationCenterDefaultText]


class EvaluationFollowupService:
    """안내·추적 기준을 읽고, 확정한 검사의 안내·추적 설정을 저장한다."""

    def __init__(self, repository: EvaluationFollowupRepository) -> None:
        self.repository = repository

    async def find_standards(
        self, center_id: int, small_checkup_ids: list[int]
    ) -> EvaluationStandards:
        """이 센터가 이 검사들을 지금 확정할 때 쓸 기준."""
        return EvaluationStandards(
            default_texts=await self.repository.find_default_texts(small_checkup_ids),
            center_default_texts=await self.repository.find_center_default_texts(
                center_id, small_checkup_ids
            ),
            cycles=await self.repository.find_cycles(small_checkup_ids),
        )

    async def find_seen_texts(
        self, center_id: int, default_text_ids: list[int], center_default_text_ids: list[int]
    ) -> SeenTexts:
        """화면이 본 번호로 찾은 문구. 다른 센터의 문구와 아직 쓰지 않는 버전은 빠진다."""
        return SeenTexts(
            default_texts=await self.repository.find_published_texts(default_text_ids),
            center_default_texts=await self.repository.find_center_texts(
                center_id, center_default_text_ids
            ),
        )

    async def save_confirmed_settings(
        self,
        dispatch_id: int,
        levels: Mapping[int, EvaluationLevel],
        standards: EvaluationStandards,
        account_id: int,
    ) -> list[EvaluationEventData]:
        """새로 확정하거나 판정을 바꾼 검사의 안내와 추적 설정을 새 등급의 기준으로 저장한다.

        직접 고친 필수 문구와 추가 문구는 그대로 둔다. 고른 주기와 직접 지정한 발송일은 기준으로
        되돌린다. 있던 값이 바뀐 검사의 이벤트를 돌려준다. 저장은 부른 쪽이 한다.

        진행 상태를 잠근 트랜잭션 안에서, 기준이 모두 있는 검사(has_standard)만 넘긴다.
        판정이 그대로인 확정 검사를 넘기면 병원이 고른 주기와 날짜가 지워진다.
        """
        guides = await self.repository.find_guides(dispatch_id)
        followups = await self.repository.find_followups(dispatch_id)
        events = []
        for small_checkup_id, level in levels.items():
            old_guide = guides.get(small_checkup_id)
            if (
                old_guide is None
                or old_guide.required_text_source != EvaluationRequiredTextSource.CUSTOM
            ):
                guide = _build_guide(dispatch_id, small_checkup_id, level, standards)
                guide.updated_by_id = account_id
                if old_guide is not None:
                    guide.id = old_guide.id
                    events += _build_change_events(
                        EvaluationEventType.REQUIRED_TEXT_CHANGED,
                        small_checkup_id,
                        account_id,
                        # 문구 번호로 원문을 찾을 수 있어 원문은 남기지 않는다
                        (_describe_guide(old_guide), _describe_guide(guide)),
                    )
                await self.repository.save_guide(guide)

            cycle = standards.cycles[small_checkup_id, level]
            followup = CheckupResultEvaluationFollowup(
                dispatch_id=dispatch_id,
                small_checkup_id=small_checkup_id,
                cycle_months=cycle.cycle_months,
                lead_days=cycle.lead_days,
                cycle_source=EvaluationCycleSource.DEFAULT,
                updated_by_id=account_id,
            )
            old_followup = followups.get(small_checkup_id)
            if old_followup is not None:
                followup.id = old_followup.id
                events += _build_change_events(
                    EvaluationEventType.FOLLOWUP_CHANGED,
                    small_checkup_id,
                    account_id,
                    (_describe_followup(old_followup), _describe_followup(followup)),
                )
            await self.repository.save_followup(followup)
        return events

    async def find_followups(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationFollowup]:
        """소분류 번호 → 확정한 추적 설정."""
        return await self.repository.find_followups(dispatch_id)

    async def find_cycles(
        self, small_checkup_ids: list[int]
    ) -> dict[tuple[int, EvaluationLevel], EvaluationCycle]:
        """(소분류 번호, 판정 등급) → 기준 추적 주기."""
        return await self.repository.find_cycles(small_checkup_ids)

    async def save_schedule_choice(
        self,
        followup: CheckupResultEvaluationFollowup,
        choice: ScheduleChoice,
        default_cycle_months: int,
        account_id: int,
    ) -> list[EvaluationEventData]:
        """예약하면서 고른 주기나 발송일을 추적 설정에 남긴다. followup 도 새 값으로 바꾼다.

        주기를 고르면 직접 지정한 날을 지우고, 날을 직접 지정하면 주기는 그대로 둔다.
        바뀐 값이 없으면 저장하지 않는다. 바뀌었으면 이벤트를 돌려준다. 이벤트 저장은 부른 쪽이
        한다. 진행 상태를 잠근 트랜잭션 안에서 부른다.
        """
        before = _describe_followup(followup)
        if choice.cycle_months is None:
            followup.custom_send_date = choice.send_date
        else:
            followup.custom_send_date = None
            followup.cycle_months = choice.cycle_months
            followup.lead_days = LEAD_DAYS_BY_CYCLE_MONTHS[choice.cycle_months]
            followup.cycle_source = (
                EvaluationCycleSource.DEFAULT
                if choice.cycle_months == default_cycle_months
                else EvaluationCycleSource.SELECTED
            )
        events = _build_change_events(
            EvaluationEventType.FOLLOWUP_CHANGED,
            followup.small_checkup_id,
            account_id,
            (before, _describe_followup(followup)),
        )
        if events:
            followup.updated_by_id = account_id
            await self.repository.save_followup(followup)
        return events

    async def delete_settings(self, dispatch_id: int) -> None:
        """다시 분류한 결과의 안내·추적 설정·의료진 소견을 지운다. 트랜잭션 안에서 부른다."""
        await self.repository.delete_settings(dispatch_id)


def _build_guide(
    dispatch_id: int, small_checkup_id: int, level: EvaluationLevel, standards: EvaluationStandards
) -> CheckupResultEvaluationGuide:
    selected = select_guide(
        small_checkup_id, level, standards.default_texts, standards.center_default_texts
    )
    if selected is None:
        raise ValueError(f"기본 안내 문구가 없습니다: {small_checkup_id} {level}")
    return CheckupResultEvaluationGuide(
        dispatch_id=dispatch_id,
        small_checkup_id=small_checkup_id,
        applied_default_text_id=selected.default_text_id,
        applied_center_default_text_id=selected.center_default_text_id,
        required_text=selected.text,
        required_text_source=selected.source,
    )


def _build_change_events(
    event_type: EvaluationEventType,
    small_checkup_id: int,
    account_id: int,
    values: tuple[dict[str, Any], dict[str, Any]],
) -> list[EvaluationEventData]:
    """바뀌기 전과 뒤 값이 다르면 이벤트 하나, 같으면 빈 목록."""
    before, after = values
    if before == after:
        return []
    return [
        EvaluationEventData(
            event_type,
            small_checkup_id=small_checkup_id,
            account_id=account_id,
            detail={"from": before, "to": after},
        )
    ]


def _describe_guide(guide: CheckupResultEvaluationGuide) -> dict[str, Any]:
    return {
        "default_text_id": guide.applied_default_text_id,
        "center_default_text_id": guide.applied_center_default_text_id,
        "required_text_source": guide.required_text_source,
    }


def _describe_followup(followup: CheckupResultEvaluationFollowup) -> dict[str, Any]:
    send_date = followup.custom_send_date
    return {
        "cycle_months": followup.cycle_months,
        "lead_days": followup.lead_days,
        "cycle_source": followup.cycle_source,
        "custom_send_date": None if send_date is None else send_date.isoformat(),
    }


def is_text_changed(
    seen_id: int | None,
    seen_rows: Mapping[int, EvaluationDefaultText | EvaluationCenterDefaultText],
    *,
    small_checkup_id: int,
    level: EvaluationLevel,
    current_text: str | None,
) -> bool:
    """화면이 본 문구의 내용이 지금 문구와 다른지. seen_id 가 None 이면 문구가 없던 화면이다.

    줄이 새로 생겨도 내용이 같으면 바뀌지 않은 것이다. 이 검사와 등급의 문구가 아니면 내용이
    같아도 다르다고 본다.
    """
    if seen_id is None:
        return current_text is not None
    seen = seen_rows.get(seen_id)
    return (
        seen is None
        or seen.small_checkup_id not in (small_checkup_id, None)
        or seen.level != level
        or seen.text != current_text
    )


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
    return SendPlan(
        _cycle_send_date(checkup_date, cycle_months, lead_days, today),
        get_send_date_source(cycle_source, custom_send_date),
    )


def get_send_date_source(
    cycle_source: EvaluationCycleSource, custom_send_date: date | None
) -> EvaluationSendDateSource:
    """발송일을 정한 방법. 날짜가 같아도 직접 지정과 주기를 구분한다."""
    if custom_send_date is not None:
        return EvaluationSendDateSource.CUSTOM
    if cycle_source == EvaluationCycleSource.SELECTED:
        return EvaluationSendDateSource.SELECTED_CYCLE
    return EvaluationSendDateSource.DEFAULT_CYCLE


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


def find_cycle_reject_reason(
    choice: ScheduleChoice, default_cycle_months: int, *, checkup_date: date, today: date
) -> EvaluationScheduleRejectReason | None:
    """고른 추적 주기로 예약할 수 없는 까닭. 직접 지정했거나 할 수 있으면 None."""
    if choice.cycle_months is None:
        return None
    if (
        choice.cycle_months <= _NEXT_DAY_MAX_CYCLE_MONTHS
        and choice.cycle_months != default_cycle_months
    ):
        return EvaluationScheduleRejectReason.CYCLE_NOT_ALLOWED
    if choice.send_date != get_cycle_preset(checkup_date, choice.cycle_months, today).send_date:
        return EvaluationScheduleRejectReason.SEND_DATE_MISMATCH
    return None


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
