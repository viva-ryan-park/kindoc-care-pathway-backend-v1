"""EvaluationRepository 통합 테스트 — 실제 MySQL 에서 쿼리를 본다."""

from datetime import UTC, datetime

from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationListDateType,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import EvaluationListFilter
from tests.factories.accounts import create_account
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


async def test_find_dispatch_reads_checkup_result() -> None:
    dispatch = await create_checkup_result_dispatch()

    found = await _repository.find_dispatch(dispatch.checkup_result_id)
    missing = await _repository.find_dispatch(999999)

    assert found is not None
    assert (found.id, found.checkup_result.id) == (dispatch.id, dispatch.checkup_result_id)
    assert missing is None


async def test_find_latest_evaluation_state_log_reads_evaluation_only() -> None:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.EVALUATION, state=EvaluationState.AI_SUCCESS
    )
    latest = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.EVALUATION, state=EvaluationState.AI_CONFIRM
    )
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.SEND, state="WAIT"
    )
    other = await create_checkup_result_dispatch()

    found = await _repository.find_latest_evaluation_state_log(dispatch.id)

    assert found is not None
    assert found.id == latest.id
    assert await _repository.find_latest_evaluation_state_log(other.id) is None


async def test_find_evaluation_state_logs_reads_changer_newest_first() -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()
    first = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.EVALUATION, state=EvaluationState.AI_SUCCESS
    )
    second = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch,
        state_type=DispatchStateType.EVALUATION,
        state=EvaluationState.AI_CONFIRM,
        account=account,
    )
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.SEND, state="WAIT"
    )

    rows = await _repository.find_evaluation_state_logs(dispatch.id)

    assert [row.id for row in rows] == [second.id, first.id]
    assert rows[0].account is not None
    assert rows[0].account.name == account.name


async def test_change_evaluation_state_keeps_writer_and_logs() -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()

    await _repository.change_evaluation_state(dispatch.id, EvaluationState.SENDING, account.id)

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    # 상태만 바꾼다. 작성자·유소견 수정 시각은 확정이 정한다
    assert (saved.evaluation_state, saved.account_id, saved.evaluation_edited_at) == (
        EvaluationState.SENDING,
        None,
        None,
    )
    log = await CheckupResultDispatchStateLog.get(dispatch_id=dispatch.id)
    assert (log.state_type, log.state, log.account_id) == (
        DispatchStateType.EVALUATION,
        "SENDING",
        account.id,
    )


async def test_update_evaluation_level_changes_level_only() -> None:
    evaluation = await create_checkup_result_evaluation(level=EvaluationLevel.HIGH)

    await _repository.update_evaluation_level(evaluation.id, EvaluationLevel.LOW)

    saved = await CheckupResultEvaluation.get(id=evaluation.id)
    assert (saved.level, saved.origin_value, saved.ai_ref_value) == (
        EvaluationLevel.LOW,
        evaluation.origin_value,
        evaluation.ai_ref_value,
    )
    assert saved.updated_at > evaluation.updated_at


async def test_cancel_send_schedules_closes_reserved_only_with_cancel_time() -> None:
    dispatch = await create_checkup_result_dispatch()
    small_checkup = await create_small_checkup()
    sent = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.SUCCESS
    )
    reserved = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    other_item = await create_checkup_result_evaluation_send_schedule(dispatch=dispatch)

    await _repository.cancel_send_schedules(dispatch.id, small_checkup.id)

    rows = {
        row.id: row
        for row in await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id)
    }
    assert [rows[row.id].status for row in (sent, reserved, other_item)] == [
        EvaluationSendStatus.SUCCESS,
        EvaluationSendStatus.CANCEL,
        EvaluationSendStatus.RESERVED,
    ]
    # 취소 시각이 상세의 "상태가 바뀐 시각"이다
    assert rows[reserved.id].updated_at > reserved.updated_at


async def test_find_reserved_send_schedule_reads_reserved_row() -> None:
    dispatch = await create_checkup_result_dispatch()
    small_checkup = await create_small_checkup()
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.CANCEL
    )
    reserved = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    done = await create_small_checkup()
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=done, status=EvaluationSendStatus.SUCCESS
    )

    found = await _repository.find_reserved_send_schedule(dispatch.id, small_checkup.id)

    assert found is not None
    assert found.id == reserved.id
    assert await _repository.find_reserved_send_schedule(dispatch.id, done.id) is None


async def test_find_send_schedules_with_registrant_reads_relations() -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account()
    first = await create_checkup_result_evaluation_send_schedule(dispatch=dispatch)
    await CheckupResultEvaluationSendSchedule.filter(id=first.id).update(account_id=account.id)
    second = await create_checkup_result_evaluation_send_schedule(dispatch=dispatch)
    await create_checkup_result_evaluation_send_schedule()

    rows = await _repository.find_send_schedules_with_registrant(dispatch.id)

    assert [row.id for row in rows] == [first.id, second.id]
    assert rows[0].account is not None
    assert (rows[0].account.name, rows[1].account) == (account.name, None)
    assert rows[0].small_checkup.name == "HDL 콜레스테롤"


async def test_find_evaluation_groups_keeps_first_order_without_empty() -> None:
    await create_small_checkup(evaluation_group="이상지질혈증")
    await create_small_checkup()
    await create_small_checkup(evaluation_group="당뇨")
    await create_small_checkup(evaluation_group="이상지질혈증")

    assert await _repository.find_evaluation_groups() == ["이상지질혈증", "당뇨"]


async def test_find_dispatches_for_download_filters_states() -> None:
    kept = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=kept.id).update(
        evaluation_state=EvaluationState.AI_CONFIRM
    )
    await create_checkup_result_dispatch()

    rows = await _repository.find_dispatches_for_download(
        _all_period_filter(), [EvaluationState.AI_CONFIRM, EvaluationState.SENDING]
    )

    assert [row.id for row in rows] == [kept.id]
    assert rows[0].checkup_result.center.name_kor == "강남센터"
