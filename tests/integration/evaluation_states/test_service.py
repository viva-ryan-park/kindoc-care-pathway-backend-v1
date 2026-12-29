"""유소견 검사별 상태·이벤트 저장 통합 테스트 — 실제 MySQL."""

from datetime import date
from typing import Any

import pytest

from app.db.models import CheckupResultEvaluationEvent, CheckupResultEvaluationState
from app.enums.checkup_results import (
    EvaluationClassifyFailReason,
    EvaluationItemSendStatus,
    EvaluationReviewStatus,
    EvaluationSendStatus,
)
from app.evaluation_states.repository import EvaluationStateRepository
from app.evaluation_states.service import EvaluationStateService
from tests.factories.accounts import create_account
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_checkup_result_evaluation_send_schedule,
)


@pytest.fixture
def service() -> EvaluationStateService:
    return EvaluationStateService(EvaluationStateRepository())


async def test_record_registered_saves_account_and_flag(service: EvaluationStateService) -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()

    await service.record_registered(dispatch.id, account.id, is_re_registered=False)
    await service.record_registered(dispatch.id, account.id, is_re_registered=True)

    events = await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id).order_by("id")
    assert [(event.event_type, event.account_id, event.detail) for event in events] == [
        ("REGISTERED", account.id, {"re_registered": False}),
        ("REGISTERED", account.id, {"re_registered": True}),
    ]
    assert {event.small_checkup_id for event in events} == {None}
    assert events[0].request_id != events[1].request_id


async def test_is_all_unresolved_looks_at_last_classification(
    service: EvaluationStateService,
) -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()
    seen = [await service.is_all_unresolved(dispatch.id)]

    await service.record_classify_failed(dispatch.id, EvaluationClassifyFailReason.ALL_UNRESOLVED)
    seen.append(await service.is_all_unresolved(dispatch.id))
    await service.record_registered(dispatch.id, account.id, is_re_registered=True)
    seen.append(await service.is_all_unresolved(dispatch.id))
    await service.record_classify_failed(
        dispatch.id, EvaluationClassifyFailReason.PROCESSING_FAILED
    )
    seen.append(await service.is_all_unresolved(dispatch.id))

    assert seen == [False, True, False, False]


async def test_sync_send_states_updates_changed_items_in_one_request(
    service: EvaluationStateService,
) -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()
    changed, unchanged = [], await create_small_checkup()
    for status in (EvaluationSendStatus.RESERVED, EvaluationSendStatus.FAIL):
        small_checkup = await create_small_checkup()
        await create_checkup_result_evaluation_send_schedule(
            dispatch=dispatch, small_checkup=small_checkup, status=status
        )
        changed.append(small_checkup.id)
    for small_checkup_id in [*changed, unchanged.id]:
        await CheckupResultEvaluationState.create(
            dispatch=dispatch,
            small_checkup_id=small_checkup_id,
            review_status=EvaluationReviewStatus.CONFIRMED,
        )

    await service.sync_send_states(dispatch.id, account_id=account.id)
    # 다시 맞춰도 달라진 것이 없으면 이벤트를 더하지 않는다
    await service.sync_send_states(dispatch.id, account_id=account.id)

    states = await CheckupResultEvaluationState.filter(dispatch_id=dispatch.id).order_by("id")
    assert [(state.send_status, state.send_date) for state in states] == [
        (EvaluationItemSendStatus.SCHEDULED, date(2026, 12, 24)),
        (EvaluationItemSendStatus.FAILED, date(2026, 12, 24)),
        (EvaluationItemSendStatus.NONE, None),
    ]
    events = await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id).order_by("id")
    assert [(event.event_type, event.small_checkup_id) for event in events] == [
        ("SCHEDULED", changed[0]),
        ("SEND_FAILED", changed[1]),
    ]
    assert len({event.request_id for event in events}) == 1


@pytest.mark.parametrize(
    ("status", "event_type", "detail"),
    [
        (EvaluationSendStatus.SUCCESS, "SENT", {"round": 2, "level": None}),
        (EvaluationSendStatus.FAIL, "SEND_FAILED", {"send_date": "2026-12-24"}),
        (EvaluationSendStatus.CANCEL, "CANCELED", {"send_date": "2026-12-24", "reason": None}),
    ],
)
async def test_sync_send_states_records_finished_schedule_without_state(
    service: EvaluationStateService,
    status: EvaluationSendStatus,
    event_type: str,
    detail: dict[str, Any],
) -> None:
    """다시 분류해 빠진 검사의 예약도 끝난 이벤트는 남긴다. 다른 검사는 건드리지 않는다."""
    dispatch = await create_checkup_result_dispatch()
    small_checkup = await create_small_checkup()
    for row_status in (EvaluationSendStatus.SUCCESS, status):
        finished = await create_checkup_result_evaluation_send_schedule(
            dispatch=dispatch, small_checkup=small_checkup, status=row_status
        )
    other = await create_checkup_result_evaluation_send_schedule(dispatch=dispatch)
    await CheckupResultEvaluationState.create(
        dispatch=dispatch,
        small_checkup_id=other.small_checkup_id,
        review_status=EvaluationReviewStatus.CONFIRMED,
    )

    await service.sync_send_states(dispatch.id, account_id=None, finished=finished)

    event = await CheckupResultEvaluationEvent.get(dispatch_id=dispatch.id)
    assert (event.event_type, event.small_checkup_id, event.account_id, event.detail) == (
        event_type,
        small_checkup.id,
        None,
        detail,
    )
    state = await CheckupResultEvaluationState.get(dispatch_id=dispatch.id)
    assert state.send_status == EvaluationItemSendStatus.NONE
