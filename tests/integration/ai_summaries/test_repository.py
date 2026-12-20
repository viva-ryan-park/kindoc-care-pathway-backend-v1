"""AI 요청 repository 통합 테스트 — 실제 MySQL."""

from datetime import UTC, datetime

from tortoise.transactions import in_transaction

from app.ai_summaries.repository import AiSummaryRepository
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationState,
    SummaryKind,
    SummaryState,
)
from tests.factories.checkup_results import (
    create_checkup_result_detail,
    create_checkup_result_dispatch,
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


async def test_update_ai_requested_saves_state_transaction_and_time_only() -> None:
    dispatch = await create_checkup_result_dispatch()
    edited_at = dispatch.summary_edited_at
    requested_at = datetime(2026, 12, 18, 1, 2, 3, tzinfo=UTC)

    await AiSummaryRepository().update_ai_requested(
        dispatch.id,
        summary_state=SummaryState.AI_SUMMARY_FAIL,
        transaction_id="enq_20261218_0123456789abcdef0123456789abcdef",
        requested_at=requested_at,
    )

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.AI_SUMMARY_FAIL
    assert saved.transaction_id == "enq_20261218_0123456789abcdef0123456789abcdef"
    assert saved.ai_requested_at == requested_at
    # 시스템 처리라 소견 수정 시각은 그대로다
    assert saved.summary_edited_at == edited_at


async def test_create_summary_state_log_without_account_is_system() -> None:
    dispatch = await create_checkup_result_dispatch()

    await AiSummaryRepository().create_summary_state_log(
        dispatch.id, SummaryState.AI_SUMMARY_PROCESSING, None
    )

    [log] = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id)
    assert (log.state_type, log.state, log.account_id) == (
        DispatchStateType.SUMMARY,
        SummaryState.AI_SUMMARY_PROCESSING,
        None,
    )


async def test_find_dispatch_by_result_key_for_update_finds_by_key() -> None:
    dispatch = await create_checkup_result_dispatch()
    checkup_result = await dispatch.checkup_result
    repository = AiSummaryRepository()

    async with in_transaction():
        found = await repository.find_dispatch_by_result_key_for_update(checkup_result.result_key)
        missing = await repository.find_dispatch_by_result_key_for_update("no-such-key")

    assert found is not None
    assert found.id == dispatch.id
    assert missing is None


async def test_create_ai_summary_adds_row_without_account() -> None:
    dispatch = await create_checkup_result_dispatch()

    await AiSummaryRepository().create_ai_summary(dispatch.id, "소견", SummaryKind.AI_SECONDARY)

    [summary] = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert (summary.summary, summary.status, summary.account_id) == (
        "소견",
        SummaryKind.AI_SECONDARY,
        None,
    )


async def test_update_summary_state_keeps_edited_time() -> None:
    dispatch = await create_checkup_result_dispatch()

    await AiSummaryRepository().update_summary_state(dispatch.id, SummaryState.AI_SUMMARY_SUCCESS)

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.AI_SUMMARY_SUCCESS
    assert saved.summary_edited_at == dispatch.summary_edited_at


async def test_has_summary_checks_only_given_kind_of_dispatch() -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    repository = AiSummaryRepository()
    await repository.create_ai_summary(dispatch.id, "다시", SummaryKind.AI_SECONDARY)
    await repository.create_ai_summary(other.id, "처음", SummaryKind.AI_PRIMARY)

    assert await repository.has_summary(dispatch.id, SummaryKind.AI_SECONDARY) is True
    assert await repository.has_summary(dispatch.id, SummaryKind.AI_PRIMARY) is False


async def test_update_evaluation_requested_sets_state_and_id_without_edited_time() -> None:
    dispatch = await create_checkup_result_dispatch()

    await AiSummaryRepository().update_evaluation_requested(
        dispatch.id, evaluation_state=EvaluationState.AI_PROCESSING, transaction_id="enq_1"
    )

    await dispatch.refresh_from_db()
    assert (dispatch.evaluation_state, dispatch.evaluation_transaction_id) == (
        EvaluationState.AI_PROCESSING,
        "enq_1",
    )
    # 시스템 처리라 관리자 수정 시각은 그대로다
    assert dispatch.evaluation_edited_at is None
    assert dispatch.transaction_id is None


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
