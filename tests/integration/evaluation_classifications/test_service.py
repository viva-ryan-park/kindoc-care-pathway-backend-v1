"""AI 판정 저장과 분류 마무리 통합 테스트 — 실제 MySQL."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise.transactions import in_transaction

from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    SmallCheckup,
)
from app.enums.checkup_results import (
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluation_classifications.repository import EvaluationClassificationRepository
from app.evaluation_classifications.schemas import EvaluationRowData
from app.evaluation_classifications.service import EvaluationClassificationService
from app.evaluation_followups.repository import EvaluationFollowupRepository
from app.evaluation_followups.service import EvaluationFollowupService
from app.evaluation_states.repository import EvaluationStateRepository
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.repository import EvaluationRepository
from app.evaluations.service import EvaluationReservationService
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_detail,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
    create_checkup_result_evaluation_send_schedule,
)

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_CONFIRMED = EvaluationReviewStatus.CONFIRMED
_PENDING = EvaluationReviewStatus.PENDING
_Send = EvaluationItemSendStatus


@pytest.fixture
def service() -> EvaluationClassificationService:
    state_service = EvaluationStateService(EvaluationStateRepository())
    return EvaluationClassificationService(
        EvaluationClassificationRepository(),
        state_service,
        EvaluationReservationService(EvaluationRepository(), state_service),
        EvaluationFollowupService(EvaluationFollowupRepository()),
    )


async def _dispatch(
    state: EvaluationState = EvaluationState.AI_PROCESSING,
) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch()
    dispatch.evaluation_state = state
    await dispatch.save()
    return dispatch


async def _item(
    dispatch: CheckupResultDispatch,
    *,
    level: EvaluationLevel | None = _HIGH,
    ai_level: EvaluationLevel | None = _HIGH,
    fail_reason: str | None = None,
    value: str = "160",
    is_managed: bool = True,
    **state: Any,
) -> SmallCheckup:
    """앞 분류에서 판정한 검사 하나. 저장된 판정의 값은 160 이고 value 는 지금 검진 결과 값이다."""
    small_checkup = await create_small_checkup(is_evaluation_use=is_managed)
    await create_checkup_result_detail(
        checkup_result=await dispatch.checkup_result, small_checkup=small_checkup, value=value
    )
    await create_checkup_result_evaluation(
        dispatch=dispatch,
        small_checkup=small_checkup,
        level=level,
        ai_level=ai_level,
        fail_reason=fail_reason,
    )
    if is_managed:
        await CheckupResultEvaluationState.create(
            dispatch=dispatch, small_checkup=small_checkup, **state
        )
    return small_checkup


async def _classified(dispatch: CheckupResultDispatch) -> None:
    """앞 분류가 끝난 이벤트."""
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch, event_type=EvaluationEventType.CLASSIFIED, request_id="before"
    )


def _row(
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None,
    *,
    value: str = "160",
    fail_reason: str | None = None,
) -> EvaluationRowData:
    return EvaluationRowData(small_checkup.id, level, level, value, "새 참고치", None, fail_reason)


async def _judgments(
    dispatch: CheckupResultDispatch,
) -> dict[int, tuple[EvaluationLevel | None, EvaluationLevel | None, str | None, str | None]]:
    return {
        row.small_checkup_id: (row.level, row.ai_level, row.origin_value, row.fail_reason)
        for row in await CheckupResultEvaluation.filter(dispatch_id=dispatch.id)
    }


async def _states(dispatch: CheckupResultDispatch) -> dict[int, CheckupResultEvaluationState]:
    return {
        state.small_checkup_id: state
        for state in await CheckupResultEvaluationState.filter(dispatch_id=dispatch.id)
    }


async def _events(dispatch: CheckupResultDispatch) -> list[tuple[str, int | None, dict[str, Any]]]:
    return [
        (event.event_type, event.small_checkup_id, event.detail)
        for event in await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id)
        .exclude(request_id="before")
        .order_by("id")
    ]


async def _saved_state(dispatch: CheckupResultDispatch) -> EvaluationState:
    return (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_state


async def _logs(dispatch: CheckupResultDispatch) -> list[str]:
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id).order_by("id")
    return [log.state for log in logs]


async def _save(
    service: EvaluationClassificationService,
    dispatch: CheckupResultDispatch,
    rows: list[EvaluationRowData],
) -> None:
    async with in_transaction(DEFAULT_CONNECTION):
        await service.save_judgments(dispatch, rows)


async def _fail(service: EvaluationClassificationService, dispatch: CheckupResultDispatch) -> None:
    async with in_transaction(DEFAULT_CONNECTION):
        await service.finish_failed(dispatch)


async def test_save_judgments_replaces_rows_and_creates_states_of_managed_items(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    old = await _item(dispatch)
    first = await create_small_checkup(is_evaluation_use=True)
    held = await create_small_checkup(is_evaluation_use=True)
    unmanaged = await create_small_checkup(is_evaluation_use=False)
    other = await create_checkup_result_evaluation()

    await _save(
        service,
        dispatch,
        [
            _row(first, _LOW),
            _row(held, None, fail_reason="ai_unresolved"),
            _row(unmanaged, _HIGH),
        ],
    )

    # 이번 판정에 없는 검사(old)는 남지 않는다
    assert await _judgments(dispatch) == {
        first.id: (_LOW, _LOW, "160", None),
        held.id: (None, None, "160", "ai_unresolved"),
        unmanaged.id: (_HIGH, _HIGH, "160", None),
    }
    states = await _states(dispatch)
    assert set(states) == {first.id, held.id}
    assert old.id not in states
    assert {state.review_status for state in states.values()} == {_PENDING}
    # 이벤트의 검사 수는 판정 대상만 센다
    assert await _events(dispatch) == [("CLASSIFIED", None, {"count": 2})]
    assert await _saved_state(dispatch) == EvaluationState.AI_SUCCESS
    assert await _logs(dispatch) == ["AI_SUCCESS"]
    assert await CheckupResultEvaluation.filter(id=other.id).exists()


async def test_save_judgments_all_managed_unresolved_is_failure(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    held = await create_small_checkup(is_evaluation_use=True)
    unmanaged = await create_small_checkup(is_evaluation_use=False)

    await _save(
        service,
        dispatch,
        [_row(held, None, fail_reason="out_of_range"), _row(unmanaged, _HIGH)],
    )

    # 판정 대상이 아닌 검사의 판정은 세지 않는다
    assert await _saved_state(dispatch) == EvaluationState.AI_FAILURE
    assert await _events(dispatch) == [("CLASSIFY_FAILED", None, {"reason": "ALL_UNRESOLVED"})]
    assert set(await _states(dispatch)) == {held.id}


async def test_save_judgments_without_managed_items_is_success(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    await _item(dispatch)

    await _save(service, dispatch, [])

    assert await _saved_state(dispatch) == EvaluationState.AI_SUCCESS
    assert await _events(dispatch) == [("CLASSIFIED", None, {"count": 0})]
    assert await _states(dispatch) == {}
    assert await _judgments(dispatch) == {}


@pytest.mark.parametrize(
    ("ai_level", "value", "fail_reason", "expected"),
    [
        # 값이 그대로면 사람이 바꾼 등급이 아니라 AI 의 앞 판정을 남긴다
        (_MEDIUM, "160", "ai_unresolved", (_MEDIUM, _MEDIUM, "160", None)),
        # 값이 달라졌으면 옛 값으로 낸 판정이다
        (_MEDIUM, "90", "ai_unresolved", (None, None, "90", "ai_unresolved")),
        # 판정 범위를 벗어난 값은 다시 물어도 판정되지 않는다
        (_MEDIUM, "160", "out_of_range", (None, None, "160", "out_of_range")),
        (None, "160", "ai_unresolved", (None, None, "160", "ai_unresolved")),
    ],
)
async def test_save_judgments_unresolved_item_keeps_previous_ai_level(
    service: EvaluationClassificationService,
    ai_level: EvaluationLevel | None,
    value: str,
    fail_reason: str,
    expected: tuple[EvaluationLevel | None, EvaluationLevel | None, str, str | None],
) -> None:
    dispatch = await _dispatch()
    item = await _item(dispatch, level=_HIGH, ai_level=ai_level)

    await _save(service, dispatch, [_row(item, None, value=value, fail_reason=fail_reason)])

    assert await _judgments(dispatch) == {item.id: expected}


async def test_save_judgments_resets_review_and_deletes_settings(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    item = await _item(
        dispatch,
        review_status=_CONFIRMED,
        reviewed_at=datetime.now(UTC),
        send_status=_Send.SENT,
        send_date=date(2026, 12, 1),
        send_round=2,
        sent_level=_MEDIUM,
    )
    await CheckupResultEvaluationDoctorNote.create(
        dispatch=dispatch, small_checkup=item, doctor_note="재검 권고"
    )
    await CheckupResultEvaluationFollowup.create(
        dispatch=dispatch,
        small_checkup=item,
        cycle_months=6,
        lead_days=30,
        cycle_source=EvaluationCycleSource.DEFAULT,
    )

    await _save(service, dispatch, [_row(item, _LOW)])

    state = (await _states(dispatch))[item.id]
    assert (state.review_status, state.reviewed_at) == (_PENDING, None)
    assert (state.send_status, state.send_date) == (_Send.NONE, None)
    # 몇 번 보냈고 마지막에 어떤 등급으로 보냈는지는 남는다
    assert (state.send_round, state.sent_level) == (2, _MEDIUM)
    assert not await CheckupResultEvaluationDoctorNote.filter(dispatch_id=dispatch.id).exists()
    assert not await CheckupResultEvaluationFollowup.filter(dispatch_id=dispatch.id).exists()


async def test_save_judgments_returned_item_restores_send_round(
    service: EvaluationClassificationService,
) -> None:
    # 지난 분류에서 빠져 상태 줄이 없던 검사가 다시 판정됐다
    dispatch = await _dispatch()
    item = await create_small_checkup(is_evaluation_use=True)
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=item, status=EvaluationSendStatus.SUCCESS
    )
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(level=_HIGH)

    await _save(service, dispatch, [_row(item, _LOW)])

    state = (await _states(dispatch))[item.id]
    assert (state.send_round, state.sent_level) == (1, _HIGH)
    assert (state.send_status, state.review_status) == (_Send.NONE, _PENDING)


async def test_save_judgments_cancels_only_unclaimed_reservations(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    await _classified(dispatch)
    scheduled: dict[str, Any] = {
        "review_status": _CONFIRMED,
        "send_status": _Send.SCHEDULED,
        "send_date": date(2026, 12, 24),
    }
    waiting = await _item(dispatch, **scheduled)
    claimed = await _item(dispatch, **scheduled)
    waiting_schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=waiting
    )
    claimed_schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=claimed
    )
    await CheckupResultEvaluationSendSchedule.filter(id=claimed_schedule.id).update(
        claimed_at=datetime.now(UTC)
    )

    await _save(service, dispatch, [_row(waiting, _LOW), _row(claimed, _LOW)])

    await waiting_schedule.refresh_from_db()
    await claimed_schedule.refresh_from_db()
    assert waiting_schedule.status == EvaluationSendStatus.CANCEL
    # 이미 나갔을 수 있어 취소로 적지 않는다
    assert claimed_schedule.status == EvaluationSendStatus.RESERVED
    assert await _events(dispatch) == [
        ("CANCELED", waiting.id, {"send_date": "2026-12-24", "reason": "RECLASSIFY"}),
        ("CLASSIFIED", None, {"count": 2}),
    ]


async def test_finish_failed_without_target_items_is_processing_failure(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    await create_checkup_result_detail(checkup_result=await dispatch.checkup_result)

    await _fail(service, dispatch)

    assert await _saved_state(dispatch) == EvaluationState.AI_FAILURE
    assert await _events(dispatch) == [("CLASSIFY_FAILED", None, {"reason": "PROCESSING_FAILED"})]
    assert await _judgments(dispatch) == {}


async def test_finish_failed_first_time_holds_target_items(
    service: EvaluationClassificationService,
) -> None:
    # 처음부터 처리하지 못했다. 의료진이 직접 분류할 수 있게 판정 대상만 분류 보류로 만든다
    dispatch = await _dispatch()
    checkup_result = await dispatch.checkup_result
    target = await create_small_checkup(is_evaluation_use=True)
    await create_checkup_result_detail(
        checkup_result=checkup_result, small_checkup=target, value="88"
    )
    await create_checkup_result_detail(checkup_result=checkup_result)

    await _fail(service, dispatch)

    assert await _judgments(dispatch) == {target.id: (None, None, "88", "ai_unresolved")}
    assert set(await _states(dispatch)) == {target.id}
    assert await _saved_state(dispatch) == EvaluationState.AI_FAILURE
    assert await _events(dispatch) == [("CLASSIFY_FAILED", None, {"reason": "ALL_UNRESOLVED"})]


async def test_finish_failed_changed_value_holds_only_that_item(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    same = await _item(dispatch, review_status=_CONFIRMED)
    out_of_range = await _item(dispatch, level=None, ai_level=None, fail_reason="out_of_range")
    changed = await _item(dispatch, value="90")

    await _fail(service, dispatch)

    assert await _judgments(dispatch) == {
        same.id: (_HIGH, _HIGH, "160", None),
        out_of_range.id: (None, None, "160", "out_of_range"),
        changed.id: (None, None, "90", "ai_unresolved"),
    }
    # 값이 바뀐 결과는 모두 다시 검토한다
    assert {state.review_status for state in (await _states(dispatch)).values()} == {_PENDING}
    assert await _saved_state(dispatch) == EvaluationState.AI_SUCCESS
    assert await _events(dispatch) == [("CLASSIFIED", None, {"count": 3})]


async def test_finish_failed_same_values_not_reviewed_finishes_with_stored(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    item = await _item(dispatch)
    before = await CheckupResultEvaluation.get(dispatch_id=dispatch.id)

    await _fail(service, dispatch)

    # 판정 줄을 그대로 쓴다
    assert (await CheckupResultEvaluation.get(dispatch_id=dispatch.id)).id == before.id
    assert set(await _states(dispatch)) == {item.id}
    assert await _saved_state(dispatch) == EvaluationState.AI_SUCCESS
    assert await _events(dispatch) == [("CLASSIFIED", None, {"count": 1})]


async def test_finish_failed_same_values_partly_reviewed_keeps_review(
    service: EvaluationClassificationService,
) -> None:
    dispatch = await _dispatch()
    reviewed = await _item(dispatch, review_status=_CONFIRMED)
    waiting = await _item(dispatch)

    await _fail(service, dispatch)

    states = await _states(dispatch)
    assert states[reviewed.id].review_status == _CONFIRMED
    assert states[waiting.id].review_status == _PENDING
    assert await _saved_state(dispatch) == EvaluationState.AI_SUCCESS
    # 분류 이벤트를 남기면 앞서 보낸 알림톡이 지난 분류의 것이 된다
    assert await _events(dispatch) == []


@pytest.mark.parametrize(
    ("schedule_status", "expected"),
    [
        (None, EvaluationState.AI_CONFIRM),
        (EvaluationSendStatus.SUCCESS, EvaluationState.ALL_SENT),
        (EvaluationSendStatus.FAIL, EvaluationState.SENDING),
    ],
)
async def test_finish_failed_same_values_all_reviewed_restores_send_stage(
    service: EvaluationClassificationService,
    schedule_status: EvaluationSendStatus | None,
    expected: EvaluationState,
) -> None:
    dispatch = await _dispatch()
    item = await _item(dispatch, review_status=_CONFIRMED)
    # 앞 분류 전의 예약은 보지 않는다
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=item, status=EvaluationSendStatus.CANCEL
    )
    await _classified(dispatch)
    if schedule_status is not None:
        await create_checkup_result_evaluation_send_schedule(
            dispatch=dispatch, small_checkup=item, status=schedule_status
        )

    await _fail(service, dispatch)

    assert await _saved_state(dispatch) == expected
    assert (await _states(dispatch))[item.id].review_status == _CONFIRMED


async def test_finish_failed_all_reviewed_as_unresolved_is_failure(
    service: EvaluationClassificationService,
) -> None:
    # 모두 확인불가로 닫은 결과. 쓸 수 있는 판정이 없다
    dispatch = await _dispatch()
    await _item(
        dispatch, level=None, ai_level=None, fail_reason="ai_unresolved", review_status=_CONFIRMED
    )

    await _fail(service, dispatch)

    assert await _saved_state(dispatch) == EvaluationState.AI_FAILURE
    assert await _events(dispatch) == [("CLASSIFY_FAILED", None, {"reason": "ALL_UNRESOLVED"})]


@pytest.mark.parametrize(
    ("state", "review_status", "is_protected"),
    [
        (EvaluationState.REGISTERED, _CONFIRMED, False),
        (EvaluationState.AI_PROCESSING, _CONFIRMED, False),
        (EvaluationState.AI_SUCCESS, _CONFIRMED, True),
        (EvaluationState.AI_FAILURE, _CONFIRMED, True),
        (EvaluationState.AI_SUCCESS, _PENDING, False),
        (EvaluationState.AI_FAILURE, _PENDING, False),
        (EvaluationState.AI_CONFIRM, _PENDING, True),
        (EvaluationState.SENDING, _PENDING, True),
        (EvaluationState.ALL_SENT, _PENDING, True),
    ],
)
async def test_is_judgment_protected(
    service: EvaluationClassificationService,
    state: EvaluationState,
    review_status: EvaluationReviewStatus,
    is_protected: bool,
) -> None:
    dispatch = await _dispatch(state)
    await _item(dispatch, review_status=review_status)

    assert await service.is_judgment_protected(dispatch) is is_protected


@pytest.mark.parametrize(
    ("state", "review_status", "fail_reason", "is_allowed"),
    [
        (EvaluationState.REGISTERED, _CONFIRMED, None, True),
        (EvaluationState.AI_PROCESSING, _CONFIRMED, None, True),
        (EvaluationState.AI_SUCCESS, _PENDING, None, True),
        (EvaluationState.AI_SUCCESS, _CONFIRMED, None, False),
        (EvaluationState.AI_FAILURE, _CONFIRMED, "ALL_UNRESOLVED", False),
        (EvaluationState.AI_FAILURE, _PENDING, "ALL_UNRESOLVED", True),
        # 처리 실패에 남은 확정은 이미 무효다. 막으면 분류실패에서 빠져나올 수 없다
        (EvaluationState.AI_FAILURE, _CONFIRMED, "PROCESSING_FAILED", True),
        (EvaluationState.AI_CONFIRM, _PENDING, None, False),
        (EvaluationState.SENDING, _PENDING, None, False),
        (EvaluationState.ALL_SENT, _PENDING, None, False),
    ],
)
async def test_can_reclassify(
    service: EvaluationClassificationService,
    state: EvaluationState,
    review_status: EvaluationReviewStatus,
    fail_reason: str | None,
    is_allowed: bool,
) -> None:
    dispatch = await _dispatch(state)
    await _item(dispatch, review_status=review_status)
    if fail_reason is not None:
        await CheckupResultEvaluationEvent.create(
            dispatch=dispatch,
            event_type=EvaluationEventType.CLASSIFY_FAILED,
            request_id="before",
            detail={"reason": fail_reason},
        )

    assert await service.can_reclassify(dispatch) is is_allowed


@pytest.mark.parametrize(
    ("status", "is_claimed", "is_allowed"),
    [
        (EvaluationSendStatus.RESERVED, True, False),
        (EvaluationSendStatus.RESERVED, False, True),
        (EvaluationSendStatus.SUCCESS, True, True),
    ],
)
async def test_can_reclassify_waits_for_send_result(
    service: EvaluationClassificationService,
    status: EvaluationSendStatus,
    is_claimed: bool,
    is_allowed: bool,
) -> None:
    dispatch = await _dispatch(EvaluationState.AI_FAILURE)
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, status=status
    )
    if is_claimed:
        await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
            claimed_at=datetime.now(UTC)
        )

    assert await service.can_reclassify(dispatch) is is_allowed
