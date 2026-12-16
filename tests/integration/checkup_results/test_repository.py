"""검진 결과·진행 상태·종합소견·상태 이력 테이블 제약 통합 테스트 (실제 MySQL)."""

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError, OperationalError

from app.db.models import (
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
    SmallCheckup,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationState,
    SummaryKind,
    SummaryState,
)
from tests.factories.accounts import create_account
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)


async def test_create_dispatch_sets_default_states() -> None:
    dispatch = await create_checkup_result_dispatch()

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.REGISTERED
    assert saved.send_state is None
    assert saved.evaluation_state == EvaluationState.REGISTERED
    assert saved.is_third_party is True


async def test_create_dispatch_stores_enum_names_as_strings() -> None:
    dispatch = await create_checkup_result_dispatch()

    rows = await connections.get("default").execute_query_dict(
        "SELECT r.checkup_type, d.resv_type, d.summary_state, d.evaluation_state "
        "FROM checkup_result_dispatches d JOIN checkup_results r ON r.id = d.checkup_result_id "
        "WHERE d.id = %s",
        [dispatch.id],
    )
    assert rows == [
        {
            "checkup_type": "TOTAL",
            "resv_type": "WALK_IN",
            "summary_state": "REGISTERED",
            "evaluation_state": "REGISTERED",
        }
    ]


async def test_update_dispatch_summary_state_stores_longest_name() -> None:
    dispatch = await create_checkup_result_dispatch()

    await CheckupResultDispatch.filter(id=dispatch.id).update(
        summary_state=SummaryState.AI_SUMMARY_PROCESSING
    )

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.AI_SUMMARY_PROCESSING


async def test_create_second_dispatch_for_same_result_raises_integrity_error() -> None:
    checkup_result = await create_checkup_result()
    await create_checkup_result_dispatch(checkup_result=checkup_result)

    with pytest.raises(IntegrityError):
        await create_checkup_result_dispatch(checkup_result=checkup_result)


async def test_delete_checkup_result_deletes_details_dispatch_summaries_and_logs() -> None:
    dispatch = await create_checkup_result_dispatch()
    await create_checkup_result_detail(checkup_result=await dispatch.checkup_result)
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="소견", status=SummaryKind.AI_PRIMARY
    )
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch,
        state_type=DispatchStateType.SUMMARY,
        state=SummaryState.AI_SUMMARY_PROCESSING,
    )

    await CheckupResult.filter(id=dispatch.checkup_result_id).delete()

    assert await CheckupResultDetail.all().count() == 0
    assert await CheckupResultDispatch.all().count() == 0
    assert await CheckupResultSummary.all().count() == 0
    assert await CheckupResultDispatchStateLog.all().count() == 0


async def test_delete_center_with_checkup_result_raises_error() -> None:
    checkup_result = await create_checkup_result()

    with pytest.raises((IntegrityError, OperationalError)):
        await CheckupCenter.filter(id=checkup_result.center_id).delete()


async def test_delete_small_checkup_keeps_detail_without_small_checkup_and_criteria() -> None:
    detail = await create_checkup_result_detail()

    await SmallCheckup.filter(id=detail.small_checkup_id).delete()

    saved = await CheckupResultDetail.get(id=detail.id)
    assert saved.small_checkup_id is None
    assert saved.small_checkup_criteria_id is None
    assert saved.value == "55"


async def test_delete_account_keeps_rows_without_account() -> None:
    account = await create_account()
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(account_id=account.id)
    summary = await CheckupResultSummary.create(
        dispatch=dispatch, summary="확정", account=account, status=SummaryKind.HUMAN_CONFIRMED
    )
    log = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch,
        account=account,
        state_type=DispatchStateType.SUMMARY,
        state=SummaryState.SUMMARY_CONFIRM,
    )

    await Account.filter(id=account.id).delete()

    assert (await CheckupResultDispatch.get(id=dispatch.id)).account_id is None
    assert (await CheckupResultSummary.get(id=summary.id)).account_id is None
    assert (await CheckupResultDispatchStateLog.get(id=log.id)).account_id is None
