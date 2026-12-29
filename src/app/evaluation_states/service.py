"""유소견 검사별 상태와 이벤트를 남기고, 그 상태로 수검자 한 명의 상태와 목록 칩을 정한다."""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from typing import NamedTuple

from app.db.models import CheckupResultEvaluationSendSchedule, CheckupResultEvaluationState
from app.enums.checkup_results import (
    EvaluationCancelReason,
    EvaluationClassifyFailReason,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationListChip,
    EvaluationPatientState,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluation_states.repository import EvaluationStateRepository
from app.evaluation_states.schemas import EvaluationEventData, EvaluationSendFields

# 분류가 끝나지 않은 단계. 수검자의 유소견 상태만으로 정한다
_CLASSIFY_STAGES = {
    EvaluationState.REGISTERED: (EvaluationPatientState.REGISTERED, EvaluationListChip.REGISTERED),
    EvaluationState.AI_PROCESSING: (
        EvaluationPatientState.CLASSIFYING,
        EvaluationListChip.CLASSIFYING,
    ),
    EvaluationState.AI_FAILURE: (
        EvaluationPatientState.CLASSIFY_FAILED,
        EvaluationListChip.CLASSIFY_FAILED,
    ),
}

_SEND_CHIPS = {
    EvaluationItemSendStatus.NONE: EvaluationListChip.UNSCHEDULED,
    EvaluationItemSendStatus.SCHEDULED: EvaluationListChip.SCHEDULED,
    EvaluationItemSendStatus.SENT: EvaluationListChip.SENT,
    EvaluationItemSendStatus.FAILED: EvaluationListChip.FAILED,
    EvaluationItemSendStatus.CANCELED: EvaluationListChip.CANCELED,
}

# 검사의 가장 나중 예약 줄 → 검사의 지금 발송 상태
_SEND_STATUS_BY_SCHEDULE = {
    EvaluationSendStatus.RESERVED: EvaluationItemSendStatus.SCHEDULED,
    EvaluationSendStatus.SUCCESS: EvaluationItemSendStatus.SENT,
    EvaluationSendStatus.FAIL: EvaluationItemSendStatus.FAILED,
    EvaluationSendStatus.CANCEL: EvaluationItemSendStatus.CANCELED,
}
_CLASSIFY_EVENT_TYPES = [EvaluationEventType.CLASSIFIED, EvaluationEventType.CLASSIFY_FAILED]


class EvaluationStateService:
    """검사별 상태와 이벤트를 남긴다. 모두 진행 상태를 잠근 트랜잭션 안에서 부른다."""

    def __init__(self, repository: EvaluationStateRepository) -> None:
        self.repository = repository

    async def exists_confirmed_state(self, dispatch_id: int) -> bool:
        """검토한 검사가 하나라도 있는지."""
        return await self.repository.exists_confirmed_state(dispatch_id)

    async def find_confirmed_small_checkup_ids(self, dispatch_id: int) -> set[int]:
        """검토한 검사들의 소분류 번호."""
        return {
            state.small_checkup_id
            for state in await self.repository.find_states(dispatch_id)
            if state.review_status == EvaluationReviewStatus.CONFIRMED
        }

    async def find_states(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationState]:
        """소분류 번호 → 검사별 상태."""
        return {
            state.small_checkup_id: state
            for state in await self.repository.find_states(dispatch_id)
        }

    async def mark_reviewed(
        self, dispatch_id: int, small_checkup_ids: list[int], account_id: int
    ) -> None:
        """검사들을 검토 완료로 바꾼다."""
        await self.repository.mark_reviewed(dispatch_id, small_checkup_ids, account_id)

    async def is_all_unresolved(self, dispatch_id: int) -> bool:
        """마지막 분류가 "AI 가 모든 검사를 판정하지 못함"으로 끝났는지."""
        return dispatch_id in await self.find_all_unresolved_ids([dispatch_id])

    async def find_all_unresolved_ids(self, dispatch_ids: list[int]) -> set[int]:
        """마지막 분류가 "AI 가 모든 검사를 판정하지 못함"으로 끝난 진행 상태들."""
        events = await self.repository.find_latest_events(
            dispatch_ids, [EvaluationEventType.REGISTERED, *_CLASSIFY_EVENT_TYPES]
        )
        return {
            event.dispatch_id
            for event in events
            if event.event_type == EvaluationEventType.CLASSIFY_FAILED
            and event.detail.get("reason") == EvaluationClassifyFailReason.ALL_UNRESOLVED
        }

    async def find_current_schedules(
        self, dispatch_id: int
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """지금 분류에서 만든 예약 줄. 다시 분류하기 전의 줄은 뺀다."""
        return select_current_schedules(
            await self.repository.find_send_schedules(dispatch_id),
            await self._find_classified_at(dispatch_id),
        )

    async def reset_states(self, dispatch_id: int, small_checkup_ids: list[int]) -> None:
        """새 판정을 저장한 뒤 검사별 상태를 검토 전으로 되돌린다.

        앞 분류에 없던 검사는 줄을 새로 만들고, 예전에 보낸 적이 있으면 발송 차수를 살린다.
        """
        await self.repository.reset_states(dispatch_id, small_checkup_ids)
        existing = {
            state.small_checkup_id for state in await self.repository.find_states(dispatch_id)
        }
        missing = [key for key in small_checkup_ids if key not in existing]
        if not missing:
            return
        schedules = await self._find_schedules_by_item(dispatch_id)
        levels = await self.repository.find_levels(dispatch_id)
        states = []
        for small_checkup_id in missing:
            state = CheckupResultEvaluationState(
                dispatch_id=dispatch_id, small_checkup_id=small_checkup_id
            )
            fields = derive_send_fields(
                state, schedules[small_checkup_id], levels.get(small_checkup_id)
            )
            state.send_round = fields.send_round
            if fields.sent_level is not None:
                state.sent_level = fields.sent_level
            states.append(state)
        await self.repository.create_states(states)

    async def sync_send_states(
        self,
        dispatch_id: int,
        *,
        account_id: int | None,
        cancel_reason: EvaluationCancelReason | None = None,
        request_id: str | None = None,
        finished: CheckupResultEvaluationSendSchedule | None = None,
    ) -> None:
        """예약 줄에 맞춰 검사별 발송 상태를 고치고, 달라진 검사마다 이벤트를 남긴다.

        cancel_reason 은 이번에 예약이 취소된 검사에만 넣는다. 계정이 없으면 시스템 처리다.
        request_id 는 같은 요청에서 다른 이벤트도 남길 때 준다.
        finished 는 발송 작업이 방금 끝낸 예약이다. 그 검사만 맞추고, 검사별 상태가 그대로여도
        (다시 분류하기 전의 예약 등) 끝난 이벤트는 남긴다.
        """
        states = await self.repository.find_states(dispatch_id)
        if finished is not None:
            states = [row for row in states if row.small_checkup_id == finished.small_checkup_id]
        elif not states:
            return
        schedules = await self._find_schedules_by_item(dispatch_id)
        levels = await self.repository.find_levels(dispatch_id)
        classified_at = await self._find_classified_at(dispatch_id)
        events = []
        for state in states:
            fields = derive_send_fields(
                state,
                schedules[state.small_checkup_id],
                levels.get(state.small_checkup_id),
                cancel_reason=cancel_reason,
                classified_at=classified_at,
            )
            if fields == _send_fields_of(state):
                continue
            await self.repository.update_send_fields(state.id, fields)
            event = build_send_event(state, fields, account_id)
            if event is not None:
                events.append(event)
        if finished is not None and not events:
            events.append(
                build_finished_event(finished.id, schedules[finished.small_checkup_id], account_id)
            )
        await self.record_events(dispatch_id, events, request_id=request_id)

    async def record_registered(
        self, dispatch_id: int, account_id: int, *, is_re_registered: bool
    ) -> None:
        """결과 등록 이벤트. 수정·덮어쓰기는 다시 등록한 것으로 남긴다."""
        await self.record_events(
            dispatch_id,
            [
                EvaluationEventData(
                    EvaluationEventType.REGISTERED,
                    account_id=account_id,
                    detail={"re_registered": is_re_registered},
                )
            ],
        )

    async def record_classified(self, dispatch_id: int, item_count: int) -> None:
        """분류 성공 이벤트. item_count 는 판정 대상 검사 수다."""
        await self.record_events(
            dispatch_id,
            [EvaluationEventData(EvaluationEventType.CLASSIFIED, detail={"count": item_count})],
        )

    async def record_classify_failed(
        self, dispatch_id: int, reason: EvaluationClassifyFailReason
    ) -> None:
        """분류실패 이벤트."""
        await self.record_events(
            dispatch_id,
            [EvaluationEventData(EvaluationEventType.CLASSIFY_FAILED, detail={"reason": reason})],
        )

    async def record_events(
        self,
        dispatch_id: int,
        events: list[EvaluationEventData],
        *,
        request_id: str | None = None,
    ) -> None:
        """이벤트들을 남긴다. 한 요청에서 나눠 남기면 같은 request_id 를 준다."""
        if events:
            await self.repository.create_events(
                dispatch_id, request_id or str(uuid.uuid4()), events
            )

    async def _find_classified_at(self, dispatch_id: int) -> datetime | None:
        event = await self.repository.find_latest_event(dispatch_id, _CLASSIFY_EVENT_TYPES)
        return None if event is None else event.created_at

    async def _find_schedules_by_item(
        self, dispatch_id: int
    ) -> dict[int, list[CheckupResultEvaluationSendSchedule]]:
        schedules: dict[int, list[CheckupResultEvaluationSendSchedule]] = defaultdict(list)
        for schedule in await self.repository.find_send_schedules(dispatch_id):
            schedules[schedule.small_checkup_id].append(schedule)
        return schedules


def select_current_schedules(
    schedules: list[CheckupResultEvaluationSendSchedule], classified_at: datetime | None
) -> list[CheckupResultEvaluationSendSchedule]:
    """마지막 분류 뒤에 만든 예약 줄. 분류한 기록이 없으면 전부다."""
    if classified_at is None:
        return schedules
    return [schedule for schedule in schedules if schedule.created_at >= classified_at]


def derive_send_fields(
    state: CheckupResultEvaluationState,
    schedules: list[CheckupResultEvaluationSendSchedule],
    level: EvaluationLevel | None,
    *,
    cancel_reason: EvaluationCancelReason | None = None,
    classified_at: datetime | None = None,
) -> EvaluationSendFields:
    """검사 하나의 예약 줄(먼저 만든 줄부터)로 발송 상태를 정한다.

    - 발송 상태는 지금 분류의 가장 나중 줄로 정한다. 검토 전이면 미예약이다
    - 발송 차수는 다시 분류하기 전까지 더한 성공 횟수다
    - 판정을 바꿔 취소한 예약은 새로 예약해야 하므로 미예약으로 본다
    """
    current = select_current_schedules(schedules, classified_at)
    latest = current[-1] if current else None
    send_status = EvaluationItemSendStatus.NONE
    if state.review_status == EvaluationReviewStatus.CONFIRMED and latest is not None:
        send_status = _SEND_STATUS_BY_SCHEDULE[latest.status]
    successes = [row for row in schedules if row.status == EvaluationSendStatus.SUCCESS]

    reason = None
    if send_status == EvaluationItemSendStatus.CANCELED:
        was_scheduled = state.send_status == EvaluationItemSendStatus.SCHEDULED
        reason = cancel_reason if was_scheduled else state.cancel_reason
    if reason == EvaluationCancelReason.JUDGMENT_CHANGE:
        send_status = EvaluationItemSendStatus.NONE
    has_send_date = send_status != EvaluationItemSendStatus.NONE

    return EvaluationSendFields(
        send_status=send_status,
        send_date=latest.send_date if latest is not None and has_send_date else None,
        send_round=len(successes),
        sent_level=(successes[-1].level or level)
        if len(successes) > state.send_round
        else state.sent_level,
        cancel_reason=reason,
    )


def build_send_event(
    state: CheckupResultEvaluationState, after: EvaluationSendFields, account_id: int | None
) -> EvaluationEventData | None:
    """발송 상태가 바뀐 것을 이벤트로. 남길 변화가 아니면 None."""
    change = _describe_send_change(state, after)
    if change is None:
        return None
    event_type, detail = change
    return EvaluationEventData(
        event_type, small_checkup_id=state.small_checkup_id, account_id=account_id, detail=detail
    )


def build_finished_event(
    schedule_id: int,
    schedules: list[CheckupResultEvaluationSendSchedule],
    account_id: int | None,
) -> EvaluationEventData:
    """끝난 예약 하나의 이벤트. schedules 는 그 검사의 예약 줄 모두다."""
    schedule = next(row for row in schedules if row.id == schedule_id)
    detail: dict[str, str | int | None]
    if schedule.status == EvaluationSendStatus.SUCCESS:
        event_type = EvaluationEventType.SENT
        send_round = sum(row.status == EvaluationSendStatus.SUCCESS for row in schedules)
        detail = {"round": send_round, "level": schedule.level}
    elif schedule.status == EvaluationSendStatus.FAIL:
        event_type = EvaluationEventType.SEND_FAILED
        detail = {"send_date": _iso(schedule.send_date)}
    else:
        event_type = EvaluationEventType.CANCELED
        detail = {"send_date": _iso(schedule.send_date), "reason": None}
    return EvaluationEventData(
        event_type,
        small_checkup_id=schedule.small_checkup_id,
        account_id=account_id,
        detail=detail,
    )


def _describe_send_change(
    state: CheckupResultEvaluationState, after: EvaluationSendFields
) -> tuple[EvaluationEventType, dict[str, str | int | None]] | None:
    if after.send_round > state.send_round:
        return EvaluationEventType.SENT, {"round": after.send_round, "level": after.sent_level}
    if after.send_status == EvaluationItemSendStatus.SCHEDULED:
        if state.send_status != EvaluationItemSendStatus.SCHEDULED:
            return EvaluationEventType.SCHEDULED, {
                "send_date": _iso(after.send_date),
                "round": after.send_round + 1,
            }
        if state.send_date == after.send_date:
            return None
        return EvaluationEventType.RESCHEDULED, {
            "from_date": _iso(state.send_date),
            "to_date": _iso(after.send_date),
        }
    if after.send_status == state.send_status:
        return None
    if after.send_status == EvaluationItemSendStatus.FAILED:
        return EvaluationEventType.SEND_FAILED, {"send_date": _iso(after.send_date)}
    if after.cancel_reason is not None:
        # 판정 변경으로 취소하면 after 에 발송일이 없다. 취소한 날짜는 앞 상태에 있다
        return EvaluationEventType.CANCELED, {
            "send_date": _iso(state.send_date),
            "reason": after.cancel_reason,
        }
    return None


def _send_fields_of(state: CheckupResultEvaluationState) -> EvaluationSendFields:
    return EvaluationSendFields(
        send_status=state.send_status,
        send_date=state.send_date,
        send_round=state.send_round,
        sent_level=state.sent_level,
        cancel_reason=state.cancel_reason,
    )


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


class ItemStatus(NamedTuple):
    """판정이 있는 검사 하나의 상태."""

    review_status: EvaluationReviewStatus
    send_status: EvaluationItemSendStatus


class PatientStatus(NamedTuple):
    """수검자 한 명의 상태와 그 수검자가 드는 칩."""

    state: EvaluationPatientState
    chips: frozenset[EvaluationListChip]


def get_item_chip(item: ItemStatus) -> EvaluationListChip:
    """검사 하나가 드는 칩. 검토 전이면 검토 필요, 아니면 발송 상태다."""
    if item.review_status == EvaluationReviewStatus.PENDING:
        return EvaluationListChip.REVIEW_REQUIRED
    return _SEND_CHIPS[item.send_status]


def get_item_filter_chips(item: ItemStatus) -> frozenset[EvaluationListChip]:
    """카테고리로 거를 때 검사 하나가 맞는 칩. 검토한 검사는 검토 완료에도 든다."""
    chip = get_item_chip(item)
    if chip == EvaluationListChip.REVIEW_REQUIRED:
        return frozenset({chip})
    return frozenset({EvaluationListChip.REVIEWED, chip})


def derive_patient_status(
    evaluation_state: EvaluationState,
    items: Iterable[ItemStatus],
    *,
    has_unclassified: bool,
    is_all_unresolved: bool,
    has_no_targets: bool,
) -> PatientStatus:
    """수검자 한 명의 상태와 칩. 상태는 할 일이 먼저 보이게 고른다.

    - items: 판정이 있는 검사들
    - has_unclassified: 분류 보류(판정이 없고 검토 전)인 검사가 있음. 나머지를 모두 보냈어도
      검토 필요다
    - is_all_unresolved: AI 가 모든 검사를 판정하지 못해 분류실패가 됨. 의료진이 직접 분류할 수 있어
      검토 필요 칩에도 든다. 모두 확인불가로 닫으면 예약할 검사가 없는 검토 완료다
    - has_no_targets: 검진 결과에 판정할 검사가 없음. 분류 단계여도 판정 없음이다
    """
    if is_all_unresolved:
        if has_unclassified:
            return PatientStatus(
                EvaluationPatientState.CLASSIFY_FAILED,
                frozenset({EvaluationListChip.CLASSIFY_FAILED, EvaluationListChip.REVIEW_REQUIRED}),
            )
        return PatientStatus(
            EvaluationPatientState.UNSCHEDULED, frozenset({EvaluationListChip.REVIEWED})
        )
    if has_no_targets:
        return PatientStatus(EvaluationPatientState.NO_FINDINGS, frozenset())
    if evaluation_state in _CLASSIFY_STAGES:
        state, chip = _CLASSIFY_STAGES[evaluation_state]
        return PatientStatus(state, frozenset({chip}))

    chips = {get_item_chip(item) for item in items}
    if has_unclassified:
        chips.add(EvaluationListChip.REVIEW_REQUIRED)
    if not chips:
        return PatientStatus(EvaluationPatientState.NO_FINDINGS, frozenset())
    state = _derive_state(chips)
    if EvaluationListChip.REVIEW_REQUIRED not in chips:
        chips.add(EvaluationListChip.REVIEWED)
    return PatientStatus(state, frozenset(chips))


def _derive_state(chips: set[EvaluationListChip]) -> EvaluationPatientState:
    """검사들의 칩으로 수검자의 상태를 고른다."""
    if EvaluationListChip.REVIEW_REQUIRED in chips:
        return EvaluationPatientState.REVIEW_REQUIRED
    if chips - {EvaluationListChip.CANCELED} == {EvaluationListChip.SENT}:
        return EvaluationPatientState.ALL_SENT
    if chips == {EvaluationListChip.UNSCHEDULED}:
        return EvaluationPatientState.UNSCHEDULED
    return EvaluationPatientState.SENDING
