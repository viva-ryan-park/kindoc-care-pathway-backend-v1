"""검진 결과·진행 상태·종합소견·상태 이력 테이블 제약 통합 테스트 (실제 MySQL)."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from tortoise import connections
from tortoise.exceptions import IntegrityError, OperationalError
from tortoise.transactions import in_transaction

from app.checkup_results.repository import CheckupResultRepository
from app.checkup_results.schemas import CheckupResultDispatchCreateData
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    CheckupResultSummary,
    SmallCheckup,
)
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    EvaluationSendStatus,
    EvaluationState,
    FollowUpSendState,
    ReservationType,
    SendState,
    SummaryKind,
    SummaryState,
)
from tests.factories.accounts import create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
    create_checkup_result_evaluation_send_schedule,
)

_EDITED_AT = datetime(2026, 12, 17, 3, 4, 5, tzinfo=UTC)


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


async def test_delete_checkup_result_deletes_evaluations() -> None:
    evaluation = await create_checkup_result_evaluation()
    dispatch = await evaluation.dispatch

    await CheckupResult.filter(id=dispatch.checkup_result_id).delete()

    assert await CheckupResultEvaluation.all().count() == 0


async def test_delete_small_checkup_with_evaluation_raises_error() -> None:
    # 판정 결과가 가리키는 소분류는 지울 수 없다
    evaluation = await create_checkup_result_evaluation()

    with pytest.raises((IntegrityError, OperationalError)):
        await SmallCheckup.filter(id=evaluation.small_checkup_id).delete()


async def test_evaluation_without_level_keeps_fail_reason() -> None:
    evaluation = await create_checkup_result_evaluation(level=None)
    await CheckupResultEvaluation.filter(id=evaluation.id).update(fail_reason="new_reason_code")

    saved = await CheckupResultEvaluation.get(id=evaluation.id)

    # AI 가 판정하지 못한 항목. 모르는 실패 사유도 그대로 둔다
    assert await CheckupResultEvaluation.filter(id=evaluation.id, level__isnull=True).exists()
    assert saved.fail_reason == "new_reason_code"


async def test_state_log_keeps_evaluation_state() -> None:
    dispatch = await create_checkup_result_dispatch()

    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch,
        state_type=DispatchStateType.EVALUATION,
        state=EvaluationState.AI_PROCESSING,
    )

    [log] = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id)
    assert (log.state_type, log.state) == (DispatchStateType.EVALUATION, "AI_PROCESSING")


async def test_delete_checkup_result_deletes_evaluation_send_schedules() -> None:
    schedule = await create_checkup_result_evaluation_send_schedule()
    dispatch = await schedule.dispatch

    await CheckupResult.filter(id=dispatch.checkup_result_id).delete()

    assert await CheckupResultEvaluationSendSchedule.all().count() == 0


async def test_delete_small_checkup_with_send_schedule_raises_error() -> None:
    # 발송 예약이 가리키는 소분류는 지울 수 없다
    schedule = await create_checkup_result_evaluation_send_schedule()

    with pytest.raises((IntegrityError, OperationalError)):
        await SmallCheckup.filter(id=schedule.small_checkup_id).delete()


async def test_delete_account_keeps_send_schedule_without_account() -> None:
    account = await create_account()
    schedule = await create_checkup_result_evaluation_send_schedule()
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(account_id=account.id)

    await Account.filter(id=account.id).delete()

    saved = await CheckupResultEvaluationSendSchedule.get(id=schedule.id)
    assert saved.account_id is None


async def test_send_schedule_keeps_status_name() -> None:
    dispatch = await create_checkup_result_dispatch()
    small_checkup = await create_small_checkup()

    await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch, small_checkup=small_checkup, send_date=date(2026, 12, 24)
    )
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.CANCEL
    )

    # 상태를 주지 않으면 예약이다. 같은 검사항목에 줄이 여러 개 쌓일 수 있다
    rows = await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id).order_by("id")
    assert [row.status for row in rows] == [
        EvaluationSendStatus.RESERVED,
        EvaluationSendStatus.CANCEL,
    ]
    raw = await connections.get("default").execute_query_dict(
        "SELECT status FROM checkup_result_evaluation_send_schedules ORDER BY id"
    )
    assert [r["status"] for r in raw] == ["RESERVED", "CANCEL"]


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


async def test_find_duplicate_checkup_result_id_same_target_center_date_returns_id() -> None:
    checkup_result = await create_checkup_result()
    await create_checkup_result_dispatch(checkup_result=checkup_result)

    duplicate_id = await _find_duplicate(checkup_result)

    assert duplicate_id == checkup_result.id


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("target_name", "김철수"),
        ("target_gender", 2),
        ("target_birthday", date(1980, 1, 3)),
        ("target_phone", "01099998888"),
        ("checkup_date", datetime(2026, 12, 2, tzinfo=UTC)),
    ],
)
async def test_find_duplicate_checkup_result_id_one_field_differs_returns_none(
    field: str, value: object
) -> None:
    checkup_result = await create_checkup_result()
    await create_checkup_result_dispatch(checkup_result=checkup_result)

    duplicate_id = await _find_duplicate(checkup_result, **{field: value})

    assert duplicate_id is None


async def test_find_duplicate_checkup_result_id_other_center_returns_none() -> None:
    checkup_result = await create_checkup_result()
    await create_checkup_result_dispatch(checkup_result=checkup_result)
    other_center = await create_checkup_center()

    duplicate_id = await _find_duplicate(checkup_result, center_id=other_center.id)

    assert duplicate_id is None


async def _find_duplicate(checkup_result: CheckupResult, **changes: Any) -> int | None:
    """팩토리가 만든 결과와 같은 기준으로 찾는다. changes 로 한 칸만 바꿔 본다."""
    key: dict[str, Any] = {
        "target_name": checkup_result.target_name,
        "target_gender": checkup_result.target_gender,
        "target_birthday": checkup_result.target_birthday,
        "target_phone": "01012345678",
        "center_id": checkup_result.center_id,
        "checkup_date": checkup_result.checkup_date,
    }
    return await CheckupResultRepository().find_duplicate_checkup_result_id(**{**key, **changes})


async def test_get_dispatch_for_update_returns_dispatch_of_result() -> None:
    dispatch = await create_checkup_result_dispatch()

    async with in_transaction(DEFAULT_CONNECTION):
        found = await CheckupResultRepository().get_dispatch_for_update(dispatch.checkup_result_id)

    assert found.id == dispatch.id


async def test_update_checkup_type_changes_only_that_result() -> None:
    checkup_result = await create_checkup_result()
    other = await create_checkup_result()

    await CheckupResultRepository().update_checkup_type(checkup_result.id, CheckupType.RECRUIT)

    assert (await CheckupResult.get(id=checkup_result.id)).checkup_type == CheckupType.RECRUIT
    assert (await CheckupResult.get(id=other.id)).checkup_type == CheckupType.TOTAL


async def test_delete_checkup_result_details_deletes_only_that_result() -> None:
    detail = await create_checkup_result_detail()
    other = await create_checkup_result_detail()

    await CheckupResultRepository().delete_checkup_result_details(detail.checkup_result_id)

    assert not await CheckupResultDetail.exists(id=detail.id)
    assert await CheckupResultDetail.exists(id=other.id)


async def test_reset_walk_in_dispatch_changes_writer_consent_and_summary_state_only() -> None:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        summary_state=SummaryState.AI_SUMMARY_SUCCESS,
        evaluation_state=EvaluationState.AI_SUCCESS,
        is_third_party=False,
        resv_type=ReservationType.ADOC,
    )
    account = await create_account()

    await CheckupResultRepository().reset_walk_in_dispatch(
        dispatch.id,
        CheckupResultDispatchCreateData(
            account_id=account.id,
            target_phone="01099998888",
            is_third_party=True,
            summary_edited_at=_EDITED_AT,
        ),
    )

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.account_id == account.id
    assert saved.is_third_party is True
    assert saved.summary_state == SummaryState.REGISTERED
    assert saved.summary_edited_at == _EDITED_AT
    assert saved.evaluation_state == EvaluationState.AI_SUCCESS
    assert saved.resv_type == ReservationType.ADOC
    assert saved.target_phone == "01012345678"
    assert saved.send_state is None


async def test_create_summary_state_log_saves_summary_type_state_and_account() -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()

    await CheckupResultRepository().create_summary_state_log(
        dispatch.id, SummaryState.REGISTERED, account.id
    )

    log = await CheckupResultDispatchStateLog.get(dispatch_id=dispatch.id)
    assert log.state_type == DispatchStateType.SUMMARY
    assert log.state == SummaryState.REGISTERED
    assert log.account_id == account.id
    assert log.send_date is None


async def test_has_been_sent_looks_only_at_own_send_success_log() -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    repository = CheckupResultRepository()
    for dispatch_id, state in [(dispatch.id, SendState.FAIL), (other.id, SendState.SUCCESS)]:
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id, state_type=DispatchStateType.SEND, state=state
        )

    assert await repository.has_been_sent(dispatch.id) is False
    assert await repository.has_been_sent(other.id) is True


async def test_mark_value_changed_updates_own_dispatch_only() -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    repository = CheckupResultRepository()

    await repository.mark_changed_after_reservation(dispatch.id)
    await repository.mark_correction_send_required(dispatch.id)

    await dispatch.refresh_from_db()
    await other.refresh_from_db()
    assert (dispatch.is_changed_after_reservation, dispatch.is_correction_send_required) == (
        True,
        True,
    )
    assert (other.is_changed_after_reservation, other.is_correction_send_required) == (
        False,
        False,
    )


async def test_create_send_available_log_saves_send_type_state_and_account() -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()

    await CheckupResultRepository().create_send_available_log(dispatch.id, account.id)

    log = await CheckupResultDispatchStateLog.get(dispatch_id=dispatch.id)
    assert log.state_type == DispatchStateType.SEND
    assert log.state == FollowUpSendState.AVAILABLE
    assert log.account_id == account.id
    assert log.send_date is None
    # 진행 상태는 발송예약 전이라 비어 있다
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state is None
