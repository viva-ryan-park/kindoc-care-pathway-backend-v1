"""FollowUpReportRepository 통합 테스트 — 실제 MySQL 에서 쿼리를 본다.

목록의 조건·정렬·건수는 test_router.py 가 본다.
"""

from datetime import date

from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
    FollowUpReportSendSchedule,
)
from app.enums.checkup_results import DispatchStateType, SendState, SummaryKind
from app.follow_up_reports.repository import FollowUpReportRepository
from tests.factories.accounts import create_account
from tests.factories.checkup_results import (
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)

_repository = FollowUpReportRepository()
_SEND_DATE = date(2099, 1, 1)


async def _create_summary(
    dispatch: CheckupResultDispatch,
    summary: str,
    status: SummaryKind | None = SummaryKind.HUMAN_PRIMARY,
) -> CheckupResultSummary:
    return await CheckupResultSummary.create(dispatch=dispatch, summary=summary, status=status)


async def _create_state_log(
    dispatch: CheckupResultDispatch, state_type: DispatchStateType = DispatchStateType.SEND
) -> CheckupResultDispatchStateLog:
    return await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=state_type, state=SendState.WAIT
    )


async def _create_reserved_dispatch() -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch()
    dispatch.send_state = SendState.WAIT
    dispatch.send_date = _SEND_DATE
    await dispatch.save(update_fields=["send_state", "send_date"])
    return dispatch


async def test_find_details_leaves_out_other_checkup_results() -> None:
    mine = await create_checkup_result_detail()
    await create_checkup_result_detail()

    details = await _repository.find_details(mine.checkup_result_id)

    assert [detail.id for detail in details] == [mine.id]


async def test_find_latest_hospital_summary_leaves_out_other_dispatches() -> None:
    dispatch = await create_checkup_result_dispatch()
    await _create_summary(dispatch, "예전 소견")
    latest = await _create_summary(dispatch, "지금 소견")
    # 나중에 쓴 다른 사람의 소견
    await _create_summary(await create_checkup_result_dispatch(), "다른 사람 소견")

    found = await _repository.find_latest_hospital_summary(dispatch.id)

    assert found is not None
    assert (found.id, found.summary) == (latest.id, "지금 소견")


async def test_find_latest_hospital_summary_leaves_out_summary_without_kind() -> None:
    dispatch = await create_checkup_result_dispatch()
    hospital_summary = await _create_summary(dispatch, "병원 소견")
    await _create_summary(dispatch, "구분이 없는 소견", status=None)

    found = await _repository.find_latest_hospital_summary(dispatch.id)

    assert found is not None
    assert found.id == hospital_summary.id


async def test_find_state_logs_leaves_out_other_dispatches_and_evaluation() -> None:
    dispatch = await create_checkup_result_dispatch()
    first = await _create_state_log(dispatch)
    second = await _create_state_log(dispatch)
    await _create_state_log(dispatch, DispatchStateType.EVALUATION)
    await _create_state_log(await create_checkup_result_dispatch())

    state_logs = await _repository.find_state_logs(dispatch.id)

    assert [state_log.id for state_log in state_logs] == [second.id, first.id]


async def test_reserve_send_changes_only_given_dispatches() -> None:
    account = await create_account()
    chosen = [await create_checkup_result_dispatch() for _ in range(2)]
    other = await create_checkup_result_dispatch()

    await _repository.reserve_send([dispatch.id for dispatch in chosen], _SEND_DATE, account.id)

    for dispatch in chosen:
        await dispatch.refresh_from_db()
        assert (dispatch.send_state, dispatch.send_date, dispatch.account_id) == (
            SendState.WAIT,
            _SEND_DATE,
            account.id,
        )
    assert await CheckupResultDispatch.exists(
        id=other.id, send_state__isnull=True, send_date__isnull=True, account_id__isnull=True
    )
    chosen_ids = {dispatch.id for dispatch in chosen}
    schedules = await FollowUpReportSendSchedule.all()
    assert {schedule.dispatch_id for schedule in schedules} == chosen_ids
    state_logs = await CheckupResultDispatchStateLog.all()
    assert {state_log.dispatch_id for state_log in state_logs} == chosen_ids


async def test_cancel_send_changes_only_given_dispatch() -> None:
    account = await create_account()
    chosen = await _create_reserved_dispatch()
    other = await _create_reserved_dispatch()

    await _repository.cancel_send(chosen.id, account.id)

    await chosen.refresh_from_db()
    assert (chosen.send_state, chosen.send_date, chosen.account_id) == (
        SendState.CANCEL,
        None,
        account.id,
    )
    await other.refresh_from_db()
    assert (other.send_state, other.send_date, other.account_id) == (
        SendState.WAIT,
        _SEND_DATE,
        None,
    )
    state_logs = await CheckupResultDispatchStateLog.all()
    assert [(state_log.dispatch_id, state_log.state) for state_log in state_logs] == [
        (chosen.id, SendState.CANCEL)
    ]
