"""FollowUpReportRepository 통합 테스트 — 실제 MySQL 에서 쿼리를 본다.

목록의 조건·정렬·건수는 test_router.py, 발송 작업의 흐름은 test_send_service.py 가 본다.
"""

import asyncio
from contextvars import Context, copy_context
from datetime import UTC, date, datetime, timedelta

from tortoise.exceptions import OperationalError
from tortoise.models import Model
from tortoise.transactions import in_transaction

from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResult,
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
    create_follow_up_report_send_schedule,
)

_repository = FollowUpReportRepository()
_SEND_DATE = date(2099, 1, 1)
_NOW = datetime(2099, 1, 1, 5, tzinfo=UTC)
# MySQL 이 NOWAIT 로 잠긴 행을 만났을 때 내는 오류 번호
_LOCK_NOWAIT_ERROR = 3572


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


async def _is_locked(model: type[Model], row_id: int, context: Context) -> bool:
    """다른 연결에서 기다리지 않고 잠가 본다. context 는 트랜잭션을 열기 전에 복사한 것이다."""

    async def lock() -> None:
        await model.select_for_update(nowait=True).get(id=row_id)

    try:
        await asyncio.create_task(lock(), context=context)
    except OperationalError as error:
        if str(_LOCK_NOWAIT_ERROR) not in str(error):
            raise
        return True
    return False


async def test_find_dispatches_for_update_locks_dispatch_and_checkup_result() -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    context = copy_context()

    async with in_transaction(DEFAULT_CONNECTION):
        found = await _repository.find_dispatches_for_update([dispatch.checkup_result_id])

        assert [row.id for row in found] == [dispatch.id]
        assert await _is_locked(CheckupResultDispatch, dispatch.id, context)
        assert await _is_locked(CheckupResult, dispatch.checkup_result_id, context)
        assert not await _is_locked(CheckupResultDispatch, other.id, context)


async def test_find_latest_send_schedules_for_update_returns_and_locks_latest() -> None:
    dispatch = await create_checkup_result_dispatch()
    await create_follow_up_report_send_schedule(dispatch=dispatch, status=SendState.CANCEL)
    latest = await create_follow_up_report_send_schedule(dispatch=dispatch)
    other = await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch()
    )
    context = copy_context()

    async with in_transaction(DEFAULT_CONNECTION):
        found = await _repository.find_latest_send_schedules_for_update([dispatch.id])

        assert {dispatch_id: row.id for dispatch_id, row in found.items()} == {
            dispatch.id: latest.id
        }
        assert await _is_locked(FollowUpReportSendSchedule, latest.id, context)
        assert not await _is_locked(FollowUpReportSendSchedule, other.id, context)


async def test_find_due_send_schedules_returns_first_created_first() -> None:
    first = await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch(), send_date=_SEND_DATE
    )
    # 나중에 만들었지만 발송일은 더 앞이다
    second = await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch(), send_date=_SEND_DATE - timedelta(days=1)
    )

    schedules = await _repository.find_due_send_schedules(
        _SEND_DATE - timedelta(days=2), _SEND_DATE
    )

    assert [schedule.id for schedule in schedules] == [first.id, second.id]


async def test_claim_send_schedule_refuses_canceled() -> None:
    schedule = await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch(), status=SendState.CANCEL
    )

    assert await _repository.claim_send_schedule(schedule.id, _NOW) is False

    await schedule.refresh_from_db()
    assert schedule.claimed_at is None


async def test_find_unconfirmed_send_schedules_excludes_claimed_at_limit() -> None:
    before_limit = await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch(),
        claimed_at=_NOW - timedelta(microseconds=1),
    )
    await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch(), claimed_at=_NOW
    )

    schedules = await _repository.find_unconfirmed_send_schedules(_NOW)

    assert [schedule.id for schedule in schedules] == [before_limit.id]


async def test_find_retryable_send_schedules_excludes_failed_at_limit() -> None:
    schedules = []
    for failed_at in (_NOW - timedelta(microseconds=1), _NOW):
        dispatch = await create_checkup_result_dispatch()
        dispatch.send_state = SendState.FAIL_RETRY
        await dispatch.save(update_fields=["send_state"])
        schedule = await create_follow_up_report_send_schedule(
            dispatch=dispatch, status=SendState.FAIL_RETRY
        )
        await FollowUpReportSendSchedule.filter(id=schedule.id).update(updated_at=failed_at)
        schedules.append(schedule)

    found = await _repository.find_retryable_send_schedules(_SEND_DATE, _NOW)

    assert [schedule.id for schedule in found] == [schedules[0].id]


async def _create_old_schedule() -> FollowUpReportSendSchedule:
    """오래전에 고친 예약 행. 끝난 시각이 새로 남는지 보려는 것이다."""
    schedule = await create_follow_up_report_send_schedule(
        dispatch=await create_checkup_result_dispatch()
    )
    await FollowUpReportSendSchedule.filter(id=schedule.id).update(
        updated_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    return schedule


async def test_expire_send_schedule_records_finished_time() -> None:
    schedule = await _create_old_schedule()
    started_at = datetime.now(UTC)

    assert await _repository.expire_send_schedule(schedule.id) is True

    await schedule.refresh_from_db()
    assert schedule.status == SendState.FAIL
    assert started_at <= schedule.updated_at <= datetime.now(UTC)


async def test_finish_send_schedule_records_finished_time() -> None:
    schedule = await _create_old_schedule()
    started_at = datetime.now(UTC)

    assert await _repository.finish_send_schedule(schedule.id, SendState.SUCCESS) is True

    await schedule.refresh_from_db()
    assert schedule.status == SendState.SUCCESS
    assert started_at <= schedule.updated_at <= datetime.now(UTC)
