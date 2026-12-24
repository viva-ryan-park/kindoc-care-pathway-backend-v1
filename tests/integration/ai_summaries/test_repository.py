"""AI 요청 repository 통합 테스트 — 실제 MySQL."""

from datetime import UTC, datetime

from tortoise.transactions import in_transaction

from app.ai_summaries.repository import AiSummaryRepository, EvaluationRowData
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationState,
)
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_detail,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
)


async def test_find_dispatch_joins_result_and_center() -> None:
    dispatch = await create_checkup_result_dispatch()

    found = await AiSummaryRepository().find_dispatch(dispatch.checkup_result_id)

    assert found is not None
    assert found.id == dispatch.id
    # 조인해 두어 다시 조회하지 않는다
    assert found.checkup_result.center.code


async def test_find_dispatch_unknown_returns_none() -> None:
    assert await AiSummaryRepository().find_dispatch(999) is None


async def test_find_details_in_saved_order_with_items() -> None:
    dispatch = await create_checkup_result_dispatch()
    checkup_result = await dispatch.checkup_result
    first = await create_checkup_result_detail(checkup_result=checkup_result)
    second = await create_checkup_result_detail(checkup_result=checkup_result)

    details = await AiSummaryRepository().find_details(checkup_result.id)

    assert [detail.id for detail in details] == [first.id, second.id]
    assert details[0].small_checkup is not None
    assert details[0].small_checkup.large_checkup.code
    assert details[0].small_checkup.middle_checkup.code
    assert details[0].small_checkup_criteria is not None


async def test_find_dispatch_by_result_key_for_update_finds_by_key() -> None:
    dispatch = await create_checkup_result_dispatch()
    checkup_result = await dispatch.checkup_result
    repository = AiSummaryRepository()

    async with in_transaction(DEFAULT_CONNECTION):
        found = await repository.find_dispatch_by_result_key_for_update(checkup_result.result_key)
        missing = await repository.find_dispatch_by_result_key_for_update("no-such-key")

    assert found is not None
    assert found.id == dispatch.id
    assert missing is None


async def test_update_evaluation_requested_sets_state_and_id_without_edited_time() -> None:
    dispatch = await create_checkup_result_dispatch()
    last_edited_at = dispatch.last_edited_at

    await AiSummaryRepository().update_evaluation_requested(
        dispatch.id, evaluation_state=EvaluationState.AI_PROCESSING, transaction_id="enq_1"
    )

    await dispatch.refresh_from_db()
    assert (dispatch.evaluation_state, dispatch.evaluation_transaction_id) == (
        EvaluationState.AI_PROCESSING,
        "enq_1",
    )
    # 시스템 처리라 수정 시각은 둘 다 그대로다
    assert dispatch.evaluation_edited_at is None
    assert dispatch.last_edited_at == last_edited_at


async def test_create_evaluation_state_log_marks_evaluation_type() -> None:
    dispatch = await create_checkup_result_dispatch()

    await AiSummaryRepository().create_evaluation_state_log(
        dispatch.id, EvaluationState.AI_FAILURE, None
    )

    [log] = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id)
    assert (log.state_type, log.state, log.account_id) == (
        DispatchStateType.EVALUATION,
        "AI_FAILURE",
        None,
    )


async def test_replace_evaluations_deletes_old_rows_and_keeps_other_dispatch() -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_evaluation()
    await create_checkup_result_evaluation(dispatch=dispatch)
    small_checkup = await create_small_checkup(code="CH7")

    await AiSummaryRepository().replace_evaluations(
        dispatch.id,
        [EvaluationRowData(small_checkup.id, None, "35", None, None, "ai_unresolved")],
    )

    [row] = await CheckupResultEvaluation.filter(dispatch_id=dispatch.id)
    assert (row.small_checkup_id, row.origin_value, row.fail_reason) == (
        small_checkup.id,
        "35",
        "ai_unresolved",
    )
    assert row.level is None
    assert await CheckupResultEvaluation.filter(id=other.id).exists()


async def test_find_evaluations_returns_rows_with_small_checkup_in_order() -> None:
    dispatch = await create_checkup_result_dispatch()
    first = await create_checkup_result_evaluation(dispatch=dispatch, level=EvaluationLevel.LOW)
    second = await create_checkup_result_evaluation(dispatch=dispatch)
    await create_checkup_result_evaluation()

    rows = await AiSummaryRepository().find_evaluations(dispatch.id)

    assert [row.id for row in rows] == [first.id, second.id]
    assert rows[0].small_checkup.code == (await first.small_checkup).code


async def test_find_small_checkup_ids_by_codes_leaves_out_unknown() -> None:
    small_checkup = await create_small_checkup(code="CH8")

    found = await AiSummaryRepository().find_small_checkup_ids_by_codes(["CH8", "CH999"])

    assert found == {"CH8": small_checkup.id}


async def test_update_evaluation_state_keeps_edited_time_and_transaction_id() -> None:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_transaction_id="enq_1")

    await AiSummaryRepository().update_evaluation_state(dispatch.id, EvaluationState.AI_SUCCESS)

    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_SUCCESS
    assert dispatch.evaluation_transaction_id == "enq_1"
    assert dispatch.evaluation_edited_at is None


async def test_update_evaluation_regenerated_sets_processing_id_and_edited_time() -> None:
    dispatch = await create_checkup_result_dispatch()
    last_edited_at = dispatch.last_edited_at
    edited_at = datetime(2026, 12, 21, 1, 2, 3, tzinfo=UTC)

    await AiSummaryRepository().update_evaluation_regenerated(
        dispatch.id, transaction_id="rgn_1", edited_at=edited_at
    )

    await dispatch.refresh_from_db()
    assert (
        dispatch.evaluation_state,
        dispatch.evaluation_transaction_id,
        dispatch.evaluation_edited_at,
    ) == (EvaluationState.AI_PROCESSING, "rgn_1", edited_at)
    # 유소견 쪽 수정이라 등록(수정)일시는 그대로다
    assert dispatch.last_edited_at == last_edited_at
