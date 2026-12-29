"""이미 있는 판정의 AI 판정 등급과 검사별 상태를 채우는 마이그레이션(0022) 통합 테스트."""

import importlib.util
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationState,
)
from app.enums.checkup_results import (
    CONFIRMED_EVALUATION_STATES,
    DispatchStateType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from tests.factories.accounts import create_account
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
    create_checkup_result_evaluation_send_schedule,
)

pytestmark = pytest.mark.usefixtures("app")

_PATH = Path(__file__).parents[3] / "migrations" / "0022_fill_evaluation_states.py"
_EDITED_AT = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)


async def _fill() -> None:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location("fill_evaluation_states", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    connection = Tortoise.get_connection(DEFAULT_CONNECTION)
    for sql in (module.FILL_AI_LEVEL_SQL, module.FILL_STATES_SQL):
        await connection.execute_script(sql)


async def _given_dispatch(evaluation_state: EvaluationState) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=evaluation_state, evaluation_edited_at=_EDITED_AT
    )
    return dispatch


async def test_fills_ai_level_with_current_level() -> None:
    judged = await create_checkup_result_evaluation(level=EvaluationLevel.LOW)
    unresolved = await create_checkup_result_evaluation(level=None)
    changed = await create_checkup_result_evaluation(level=EvaluationLevel.LOW)
    # 이미 있는 AI 판정은 덮지 않는다
    await CheckupResultEvaluation.filter(id=changed.id).update(ai_level=EvaluationLevel.HIGH)

    await _fill()

    rows = await CheckupResultEvaluation.all().values_list("id", "ai_level")
    assert dict(rows) == {
        judged.id: EvaluationLevel.LOW,
        unresolved.id: None,
        changed.id: EvaluationLevel.HIGH,
    }


@pytest.mark.parametrize("evaluation_state", list(EvaluationState))
async def test_reviewed_only_when_dispatch_is_confirmed(evaluation_state: EvaluationState) -> None:
    dispatch = await _given_dispatch(evaluation_state)
    await create_checkup_result_evaluation(dispatch=dispatch)

    await _fill()

    state = await CheckupResultEvaluationState.get(dispatch_id=dispatch.id)
    is_confirmed = evaluation_state in CONFIRMED_EVALUATION_STATES
    assert (state.review_status, state.reviewed_at) == (
        (EvaluationReviewStatus.CONFIRMED, _EDITED_AT)
        if is_confirmed
        else (EvaluationReviewStatus.PENDING, None)
    )
    assert state.reviewed_by_id is None
    assert (state.send_status, state.send_date) == (EvaluationItemSendStatus.NONE, None)
    assert state.send_round == 0
    assert await CheckupResultEvaluationState.exists(
        id=state.id, sent_level__isnull=True, cancel_reason__isnull=True
    )


async def test_reviewer_comes_from_last_confirm_log() -> None:
    dispatch = await _given_dispatch(EvaluationState.SENDING)
    await create_checkup_result_evaluation(dispatch=dispatch)
    first, last, other = [await create_account() for _ in range(3)]
    logs = [
        await CheckupResultDispatchStateLog.create(
            dispatch=dispatch, account=account, state_type=state_type, state=state
        )
        for account, state_type, state in (
            (first, DispatchStateType.EVALUATION, EvaluationState.AI_CONFIRM),
            (last, DispatchStateType.EVALUATION, EvaluationState.AI_CONFIRM),
            (other, DispatchStateType.EVALUATION, EvaluationState.SENDING),
        )
    ]
    confirmed_at = datetime(2026, 12, 9, 2, 0, tzinfo=UTC)
    await CheckupResultDispatchStateLog.filter(id=logs[1].id).update(created_at=confirmed_at)

    await _fill()

    state = await CheckupResultEvaluationState.get(dispatch_id=dispatch.id)
    assert (state.reviewed_at, state.reviewed_by_id) == (confirmed_at, last.id)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (EvaluationSendStatus.RESERVED, EvaluationItemSendStatus.SCHEDULED),
        (EvaluationSendStatus.SUCCESS, EvaluationItemSendStatus.SENT),
        (EvaluationSendStatus.FAIL, EvaluationItemSendStatus.FAILED),
        (EvaluationSendStatus.FAIL_RETRY, EvaluationItemSendStatus.FAILED),
        (EvaluationSendStatus.CANCEL, EvaluationItemSendStatus.CANCELED),
    ],
)
async def test_send_status_comes_from_last_schedule(
    status: EvaluationSendStatus, expected: EvaluationItemSendStatus
) -> None:
    dispatch = await _given_dispatch(EvaluationState.SENDING)
    small_checkup = await create_small_checkup()
    await create_checkup_result_evaluation(
        dispatch=dispatch, small_checkup=small_checkup, level=EvaluationLevel.MEDIUM
    )
    for schedule_status, send_date in (
        (EvaluationSendStatus.SUCCESS, date(2026, 12, 20)),
        (status, date(2026, 12, 24)),
    ):
        await create_checkup_result_evaluation_send_schedule(
            dispatch=dispatch,
            small_checkup=small_checkup,
            status=schedule_status,
            send_date=send_date,
        )
    # 다른 검사의 예약은 섞이지 않는다
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, status=EvaluationSendStatus.SUCCESS
    )

    await _fill()

    state = await CheckupResultEvaluationState.get(dispatch_id=dispatch.id)
    assert (state.send_status, state.send_date) == (expected, date(2026, 12, 24))
    assert state.send_round == (2 if status == EvaluationSendStatus.SUCCESS else 1)
    assert state.sent_level == EvaluationLevel.MEDIUM


async def test_unconfirmed_dispatch_keeps_only_send_count() -> None:
    dispatch = await _given_dispatch(EvaluationState.AI_SUCCESS)
    small_checkup = await create_small_checkup()
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=small_checkup)
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.SUCCESS
    )

    await _fill()

    state = await CheckupResultEvaluationState.get(dispatch_id=dispatch.id)
    assert (state.send_status, state.send_date) == (EvaluationItemSendStatus.NONE, None)
    assert (state.send_round, state.sent_level) == (1, EvaluationLevel.HIGH)


async def test_fills_one_state_per_checkup_even_when_run_twice() -> None:
    dispatch = await _given_dispatch(EvaluationState.AI_CONFIRM)
    small_checkup = await create_small_checkup()
    # 같은 검사의 판정이 둘이면 나중 줄을 쓴다
    for level in (EvaluationLevel.LOW, EvaluationLevel.HIGH):
        await create_checkup_result_evaluation(
            dispatch=dispatch, small_checkup=small_checkup, level=level
        )
    # 판정이 없는 검사도 상태를 가진다
    unresolved = await create_checkup_result_evaluation(dispatch=dispatch, level=None)
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.SUCCESS
    )

    for _ in range(2):
        await _fill()

    states = await CheckupResultEvaluationState.all().order_by("small_checkup_id")
    assert [(state.small_checkup_id, state.sent_level) for state in states] == [
        (small_checkup.id, EvaluationLevel.HIGH),
        (unresolved.small_checkup_id, None),
    ]
