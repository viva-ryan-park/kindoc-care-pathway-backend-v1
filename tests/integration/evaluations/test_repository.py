"""EvaluationRepository 통합 테스트 — 실제 MySQL 에서 쿼리를 본다."""

from datetime import UTC, datetime

from app.enums.checkup_results import (
    EvaluationLevel,
    EvaluationListDateType,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import EvaluationListFilter
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
    create_checkup_result_evaluation_send_schedule,
)

_repository = EvaluationRepository()


def _all_period_filter() -> EvaluationListFilter:
    return EvaluationListFilter(
        date_type=EvaluationListDateType.CREATED,
        start_at=datetime(2000, 1, 1, tzinfo=UTC),
        end_at=datetime(2100, 1, 1, tzinfo=UTC),
        search=None,
        center_codes=None,
        small_checkup_codes=None,
        center_ids=None,
    )


async def test_count_evaluation_states_groups_by_state() -> None:
    for state in (EvaluationState.AI_SUCCESS, EvaluationState.AI_SUCCESS, EvaluationState.SENDING):
        dispatch = await create_checkup_result_dispatch()
        dispatch.evaluation_state = state
        await dispatch.save(update_fields=["evaluation_state"])

    counts = await _repository.count_evaluation_states(_all_period_filter())

    assert counts == {EvaluationState.AI_SUCCESS: 2, EvaluationState.SENDING: 1}


async def test_find_judged_evaluations_leaves_out_unjudged_and_other_dispatches() -> None:
    dispatch = await create_checkup_result_dispatch()
    judged = await create_checkup_result_evaluation(dispatch=dispatch, level=EvaluationLevel.LOW)
    await create_checkup_result_evaluation(dispatch=dispatch, level=None)
    await create_checkup_result_evaluation(level=EvaluationLevel.HIGH)

    rows = await _repository.find_judged_evaluations([dispatch.id])

    assert [row.id for row in rows] == [judged.id]
    # 소분류와 그 분류를 함께 읽는다
    assert rows[0].small_checkup.middle_checkup.name == "지질"
    assert rows[0].small_checkup.large_checkup.name == "혈액"


async def test_find_send_schedules_returns_rows_in_created_order() -> None:
    dispatch = await create_checkup_result_dispatch()
    small_checkup = await create_small_checkup()
    first = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.CANCEL
    )
    second = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    await create_checkup_result_evaluation_send_schedule()

    rows = await _repository.find_send_schedules([dispatch.id])

    assert [row.id for row in rows] == [first.id, second.id]


async def test_find_rows_with_no_dispatch_returns_empty() -> None:
    await create_checkup_result_evaluation()
    await create_checkup_result_evaluation_send_schedule()

    assert await _repository.find_judged_evaluations([]) == []
    assert await _repository.find_send_schedules([]) == []
