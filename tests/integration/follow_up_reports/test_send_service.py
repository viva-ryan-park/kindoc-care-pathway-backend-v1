"""추적관찰 보고서 알림톡 발송 작업 통합 테스트 — 예약을 집어 메시지허브에 넣기까지.

메시지허브 표는 같은 테스트 DB 에 있다. 실제 알림톡은 나가지 않는다.
"""

import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi import FastAPI
from pytest_mock import MockerFixture

from app.db.models import (
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    FollowUpReportSendSchedule,
    Notification,
)
from app.enums.checkup_results import SendState
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.service import FollowUpSendService, follow_up_alimtalk_client_key
from app.integrations.msghub.client import MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_follow_up_report_send_schedule,
)

pytestmark = pytest.mark.usefixtures("app")

_SEND_DATE = date(2026, 12, 24)
_SEND_AT = datetime(2026, 12, 24, 14, 0, tzinfo=KST).astimezone(UTC)
_NEXT_CYCLE = _SEND_AT + timedelta(minutes=10)
_EDITED_AT = datetime(2026, 12, 2, 1, tzinfo=UTC)
_TEMPLATE_CODE = "RESULT_SEND"


@pytest.fixture(autouse=True)
async def _notification(app: FastAPI) -> Notification:
    # 유소견 안내 템플릿이 함께 있어도 추적관찰 템플릿을 쓴다
    row = await _create_notification(_TEMPLATE_CODE, "RESULT_DISPATCH")
    await _create_notification("EVAL_SEND", "EVALUATION_SEND_SCHEDULE")
    return row


async def _create_notification(template_code: str, msg_type: str) -> Notification:
    return await Notification.create(
        template_code=template_code, body="", msg_type=msg_type, data={}
    )


def _service(*, enabled: bool = True) -> FollowUpSendService:
    return FollowUpSendService(
        FollowUpReportRepository(),
        MsgHubClient(enabled=enabled),
        environment="test",
        send_time=time(14, 0),
    )


def _key(schedule: FollowUpReportSendSchedule) -> str:
    return f"pw1-rd-test-{schedule.id}"


async def _given(
    send_date: date = _SEND_DATE,
    status: SendState = SendState.WAIT,
    claimed_at: datetime | None = None,
) -> FollowUpReportSendSchedule:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        send_state=status, send_date=send_date, is_third_party=True, last_edited_at=_EDITED_AT
    )
    return await create_follow_up_report_send_schedule(
        dispatch=dispatch, send_date=send_date, status=status, claimed_at=claimed_at
    )


async def _saved(schedule: FollowUpReportSendSchedule) -> FollowUpReportSendSchedule:
    return await FollowUpReportSendSchedule.get(id=schedule.id)


async def _keys() -> list[str]:
    return [row.client_key for row in await UmsMsg.all().order_by("client_key")]


async def _logs() -> list[tuple[str, str, int | None]]:
    rows = await CheckupResultDispatchStateLog.all().order_by("id")
    return [(row.state_type, row.state, row.account_id) for row in rows]


async def test_register_sends_current_values() -> None:
    schedule = await _given()
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    # 예약한 뒤 고친 이름과 전화번호로 나간다. 검진일은 한국 날짜다
    await CheckupResult.filter(id=dispatch.checkup_result_id).update(
        target_name="김바뀜", checkup_date=datetime(2026, 11, 30, 15, tzinfo=UTC)
    )
    await CheckupResultDispatch.filter(id=dispatch.id).update(target_phone="01099998888")

    await _service().register_due_schedules(_SEND_AT)

    row = await UmsMsg.get(client_key=_key(schedule))
    assert (row.msg_status, row.template_code, row.phone) == (
        "ready",
        _TEMPLATE_CODE,
        "01099998888",
    )
    result = await CheckupResult.get(id=dispatch.checkup_result_id).select_related("center")
    assert json.loads(row.kv_json or "") == {
        "name": "김바뀜",
        "center": result.center.name_kor,
        "done_date": "2026-12-01",
        "key": result.result_key,
    }
    saved = await _saved(schedule)
    assert saved.status == SendState.WAIT
    assert saved.claimed_at is not None
    assert saved.msghub_registered_at is not None
    assert abs(row.req_date - saved.msghub_registered_at) < timedelta(seconds=1)
    # 실제로 나갈 때까지 발송예약이고 이력도 없다
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state == SendState.WAIT
    assert await _logs() == []


@pytest.mark.parametrize(
    ("send_date", "is_sent"),
    [
        (date(2026, 12, 21), False),
        (date(2026, 12, 22), True),
        (date(2026, 12, 24), True),
        (date(2026, 12, 25), False),
    ],
)
async def test_register_takes_three_days(send_date: date, is_sent: bool) -> None:
    schedule = await _given(send_date)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == ([_key(schedule)] if is_sent else [])


async def test_register_skips_closed_and_claimed() -> None:
    for status in (SendState.CANCEL, SendState.SUCCESS, SendState.FAIL, SendState.FAIL_RETRY):
        await _given(status=status)
    await _given(claimed_at=_SEND_AT)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == []


@pytest.mark.parametrize(("enabled", "now"), [(True, _NEXT_CYCLE), (False, _SEND_AT)])
async def test_register_outside_time_or_disabled_does_not_claim(
    enabled: bool, now: datetime
) -> None:
    schedule = await _given()

    await _service(enabled=enabled).register_due_schedules(now)

    assert await _keys() == []
    assert (await _saved(schedule)).claimed_at is None


async def test_register_on_two_servers_sends_once(mocker: MockerFixture) -> None:
    schedules = [await _given() for _ in range(3)]
    register = mocker.spy(MsgHubClient, "register")

    await asyncio.gather(
        _service().register_due_schedules(_SEND_AT), _service().register_due_schedules(_SEND_AT)
    )

    assert await _keys() == sorted(_key(schedule) for schedule in schedules)
    assert register.await_count == 3


async def test_register_without_consent_cancels() -> None:
    schedule = await _given()
    await CheckupResultDispatch.filter(id=schedule.dispatch_id).update(is_third_party=False)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == []
    assert (await _saved(schedule)).status == SendState.CANCEL
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    assert (dispatch.send_state, dispatch.send_date) == (SendState.CANCEL, None)
    # 사람이 한 일이 아니라 등록(수정)일시는 그대로고, 이력의 변경자는 비어 있다
    assert dispatch.last_edited_at == _EDITED_AT
    assert await _logs() == [("SEND", "CANCEL", None)]


async def test_register_uses_latest_template() -> None:
    await _given()
    await _create_notification("RESULT_SEND_V2", "RESULT_DISPATCH")

    await _service().register_due_schedules(_SEND_AT)

    assert [row.template_code for row in await UmsMsg.all()] == ["RESULT_SEND_V2"]


@pytest.mark.parametrize("has_row", [False, True])
async def test_register_without_template_marks_fail_retry(has_row: bool) -> None:
    schedule = await _given()
    if has_row:
        # 행은 있는데 템플릿 코드가 비어 있다
        await Notification.filter(msg_type="RESULT_DISPATCH").update(template_code="")
    else:
        await Notification.filter(msg_type="RESULT_DISPATCH").delete()

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == []
    assert (await _saved(schedule)).status == SendState.FAIL_RETRY
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    # 다시 시도할 건이라 발송일은 남는다
    assert (dispatch.send_state, dispatch.send_date) == (SendState.FAIL_RETRY, _SEND_DATE)
    assert await _logs() == [("SEND", "FAIL_RETRY", None)]


@pytest.mark.parametrize("error", [MsgHubRequestError("register"), RuntimeError("예상 못 한 오류")])
async def test_register_error_keeps_claim_and_sends_next(
    mocker: MockerFixture, error: Exception
) -> None:
    first, second = await _given(), await _given()
    register = MsgHubClient.register

    async def _fail_first(client: MsgHubClient, message: MsgHubMessage) -> bool:
        if message.client_key == _key(first):
            raise error
        return await register(client, message)

    mocker.patch.object(MsgHubClient, "register", _fail_first)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == [_key(second)]
    # 들어갔는지 몰라 집은 채로 둔다
    saved = await _saved(first)
    assert (saved.status, saved.msghub_registered_at) == (SendState.WAIT, None)
    assert saved.claimed_at is not None


async def test_confirm_checks_msghub() -> None:
    found, missing = await _given(claimed_at=_SEND_AT), await _given(claimed_at=_SEND_AT)
    await UmsMsg.create(
        client_key=_key(found),
        traffic_type="normal",
        req_date=_SEND_AT,
        msg_status="request",
        template_code=_TEMPLATE_CODE,
    )

    await _service().confirm_claimed_schedules(_NEXT_CYCLE)

    saved = await _saved(found)
    assert (saved.status, saved.msghub_registered_at) == (SendState.WAIT, _SEND_AT)
    assert (await _saved(missing)).status == SendState.FAIL_RETRY
    assert await _logs() == [("SEND", "FAIL_RETRY", None)]


async def test_confirm_leaves_just_claimed_and_registered() -> None:
    just_claimed = await _given(claimed_at=_NEXT_CYCLE - timedelta(minutes=4))
    registered = await _given(claimed_at=_SEND_AT)
    await FollowUpReportSendSchedule.filter(id=registered.id).update(msghub_registered_at=_SEND_AT)

    await _service().confirm_claimed_schedules(_NEXT_CYCLE)

    for schedule in (just_claimed, registered):
        assert (await _saved(schedule)).status == SendState.WAIT


async def test_confirm_disabled_or_read_error_waits_next_cycle(mocker: MockerFixture) -> None:
    schedule = await _given(claimed_at=_SEND_AT)

    await _service(enabled=False).confirm_claimed_schedules(_NEXT_CYCLE)
    mocker.patch.object(
        MsgHubClient, "find_registered_client_keys", side_effect=MsgHubRequestError("read")
    )
    await _service().confirm_claimed_schedules(_NEXT_CYCLE)

    saved = await _saved(schedule)
    assert (saved.status, saved.msghub_registered_at) == (SendState.WAIT, None)


async def test_confirm_one_error_does_not_stop_others(mocker: MockerFixture) -> None:
    first, second = await _given(claimed_at=_SEND_AT), await _given(claimed_at=_SEND_AT)
    change = FollowUpReportRepository.change_send_state_by_system

    async def _fail_first(
        repository: FollowUpReportRepository, dispatch_id: int, send_state: SendState
    ) -> None:
        if dispatch_id == first.dispatch_id:
            raise RuntimeError("DB 오류")
        await change(repository, dispatch_id, send_state)

    mocker.patch.object(FollowUpReportRepository, "change_send_state_by_system", _fail_first)

    await _service().confirm_claimed_schedules(_NEXT_CYCLE)

    # 예약 줄과 진행 상태는 함께 바뀌거나 함께 그대로다
    assert (await _saved(first)).status == SendState.WAIT
    assert (await _saved(second)).status == SendState.FAIL_RETRY


async def test_finished_schedule_is_not_changed_again(mocker: MockerFixture) -> None:
    schedule = await _given(claimed_at=_SEND_AT)
    find = MsgHubClient.find_registered_client_keys

    async def _finish_while_reading(
        client: MsgHubClient, client_keys: list[str], months: list[date]
    ) -> set[str]:
        # 메시지허브를 읽는 사이 다른 서버가 먼저 끝냈다
        await FollowUpReportSendSchedule.filter(id=schedule.id).update(status=SendState.FAIL)
        return await find(client, client_keys, months)

    mocker.patch.object(MsgHubClient, "find_registered_client_keys", _finish_while_reading)

    await _service().confirm_claimed_schedules(_NEXT_CYCLE)

    assert (await _saved(schedule)).status == SendState.FAIL
    assert await _logs() == []


async def _registered() -> FollowUpReportSendSchedule:
    """메시지허브에 넣고 결과를 기다리는 예약."""
    schedule = await _given(claimed_at=_SEND_AT)
    await FollowUpReportSendSchedule.filter(id=schedule.id).update(msghub_registered_at=_SEND_AT)
    return schedule


async def _failed(failed_at: datetime = _SEND_AT) -> FollowUpReportSendSchedule:
    """메시지허브에 넣지 못한 발송실패(재시도)."""
    schedule = await _given(status=SendState.FAIL_RETRY, claimed_at=failed_at)
    await FollowUpReportSendSchedule.filter(id=schedule.id).update(updated_at=failed_at)
    return schedule


async def _msghub_row(
    schedule: FollowUpReportSendSchedule, status: str, done_code: str | None = None
) -> None:
    await UmsMsg.create(
        client_key=_key(schedule),
        traffic_type="normal",
        req_date=_SEND_AT,
        msg_status=status,
        template_code=_TEMPLATE_CODE,
        done_code=done_code,
    )


async def _rows(schedule: FollowUpReportSendSchedule) -> list[FollowUpReportSendSchedule]:
    return await FollowUpReportSendSchedule.filter(dispatch_id=schedule.dispatch_id).order_by("id")


async def _state(schedule: FollowUpReportSendSchedule) -> tuple[SendState | None, date | None]:
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    # 발송 작업은 어느 단계에서도 등록(수정)일시를 바꾸지 않는다
    assert dispatch.last_edited_at == _EDITED_AT
    return dispatch.send_state, dispatch.send_date


async def test_read_results_finishes_as_system() -> None:
    success, fail, waiting = await _registered(), await _registered(), await _registered()
    await _msghub_row(success, "complete", "10000")
    await _msghub_row(fail, "complete", "32120")
    await _msghub_row(waiting, "request")

    await _service().read_send_results(_SEND_AT)

    expected = [SendState.SUCCESS, SendState.FAIL, SendState.WAIT]
    rows = (success, fail, waiting)
    assert [(await _saved(row)).status for row in rows] == expected
    assert [await _state(row) for row in rows] == [(state, _SEND_DATE) for state in expected]
    assert await _logs() == [("SEND", "SUCCESS", None), ("SEND", "FAIL", None)]


async def test_read_results_error_waits_next_cycle(mocker: MockerFixture) -> None:
    schedule = await _registered()
    mocker.patch.object(MsgHubClient, "find_results", side_effect=MsgHubRequestError("read"))

    await _service().read_send_results(_SEND_AT)

    assert (await _saved(schedule)).status == SendState.WAIT


async def test_read_results_one_error_does_not_stop_others(mocker: MockerFixture) -> None:
    first, second = await _registered(), await _registered()
    for schedule in (first, second):
        await _msghub_row(schedule, "complete", "10000")
    finish = FollowUpReportRepository.finish_send_schedule

    async def _fail_first(
        repository: FollowUpReportRepository, schedule_id: int, status: SendState
    ) -> bool:
        if schedule_id == first.id:
            raise RuntimeError("DB 오류")
        return await finish(repository, schedule_id, status)

    mocker.patch.object(FollowUpReportRepository, "finish_send_schedule", _fail_first)

    await _service().read_send_results(_SEND_AT)

    assert (await _saved(first)).status == SendState.WAIT
    assert (await _saved(second)).status == SendState.SUCCESS


async def test_retry_creates_system_schedule_and_sends_in_same_cycle() -> None:
    schedule = await _failed()

    await _service().run_cycle(_SEND_AT + timedelta(hours=1))

    failed, replacement = await _rows(schedule)
    assert failed.status == SendState.FAIL_RETRY
    assert (replacement.status, replacement.send_date, replacement.account_id) == (
        SendState.WAIT,
        _SEND_DATE,
        None,
    )
    assert replacement.msghub_registered_at is not None
    assert await _keys() == [_key(replacement)]
    assert await _state(schedule) == (SendState.WAIT, _SEND_DATE)
    log = await CheckupResultDispatchStateLog.get()
    assert (log.state, log.send_date, log.account_id) == ("WAIT", _SEND_DATE, None)


@pytest.mark.parametrize(
    ("failed_at", "now"),
    [
        # 같은 시각에 실패한 줄은 다음 시각까지 기다린다
        (_SEND_AT + timedelta(minutes=1), _SEND_AT + timedelta(minutes=5)),
        # 넣는 시각이 아니다
        (_SEND_AT, _SEND_AT + timedelta(minutes=30)),
    ],
)
async def test_retry_waits_next_attempt(failed_at: datetime, now: datetime) -> None:
    schedule = await _failed(failed_at)

    await _service().retry_failed_schedules(now)

    assert len(await _rows(schedule)) == 1


@pytest.mark.parametrize("state", [SendState.WAIT, SendState.CANCEL])
async def test_retry_and_expire_skip_result_staff_changed(state: SendState) -> None:
    schedule = await _failed()
    # 담당자가 다시 예약했거나, 다시 예약한 것을 취소했다
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    await create_follow_up_report_send_schedule(
        dispatch=dispatch, send_date=date(2027, 1, 30), status=state
    )
    await CheckupResultDispatch.filter(id=dispatch.id).update(send_state=state)

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))
    await _service().expire_schedules(_SEND_AT + timedelta(days=5))

    assert [row.status for row in await _rows(schedule)] == [SendState.FAIL_RETRY, state]
    assert await _logs() == []


async def test_retry_uses_only_latest_failed_row() -> None:
    first = await _failed()
    dispatch = await CheckupResultDispatch.get(id=first.dispatch_id)
    second = await create_follow_up_report_send_schedule(
        dispatch=dispatch, send_date=_SEND_DATE, status=SendState.FAIL_RETRY, claimed_at=_SEND_AT
    )
    await FollowUpReportSendSchedule.filter(id=second.id).update(updated_at=_SEND_AT)

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))

    # 실패가 두 번이어도 새 예약은 하나다
    assert len(await _rows(first)) == 3


async def test_retry_on_two_servers_creates_once() -> None:
    schedule = await _failed()
    now = _SEND_AT + timedelta(hours=1)

    await asyncio.gather(
        _service().retry_failed_schedules(now), _service().retry_failed_schedules(now)
    )

    assert len(await _rows(schedule)) == 2


async def test_retry_restores_row_found_in_msghub() -> None:
    schedule = await _failed()
    # 없다고 본 뒤에 들어갔다. 다시 넣으면 두 번 나간다
    await _msghub_row(schedule, "request")

    await _service().run_cycle(_SEND_AT + timedelta(hours=1))

    (saved,) = await _rows(schedule)
    assert (saved.status, saved.msghub_registered_at) == (SendState.WAIT, _SEND_AT)
    assert await _keys() == [_key(schedule)]
    assert await _state(schedule) == (SendState.WAIT, _SEND_DATE)
    assert await _logs() == [("SEND", "WAIT", None)]


async def test_retry_and_expire_read_error_do_nothing(mocker: MockerFixture) -> None:
    schedule = await _failed()
    mocker.patch.object(
        MsgHubClient, "find_registered_client_keys", side_effect=MsgHubRequestError("read")
    )

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))
    await _service().expire_schedules(_SEND_AT + timedelta(days=5))

    assert [row.status for row in await _rows(schedule)] == [SendState.FAIL_RETRY]


async def test_retry_one_error_does_not_stop_others(mocker: MockerFixture) -> None:
    first, second = await _failed(), await _failed()
    change = FollowUpReportRepository.change_send_state_by_system

    async def _fail_first(
        repository: FollowUpReportRepository,
        dispatch_id: int,
        send_state: SendState,
        send_date: date | None = None,
    ) -> None:
        if dispatch_id == first.dispatch_id:
            raise RuntimeError("DB 오류")
        await change(repository, dispatch_id, send_state, send_date)

    mocker.patch.object(FollowUpReportRepository, "change_send_state_by_system", _fail_first)

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))

    # 새 예약과 진행 상태는 함께 바뀌거나 함께 그대로다
    assert (len(await _rows(first)), len(await _rows(second))) == (1, 2)


async def test_expire_fails_unsent_after_last_attempt() -> None:
    failed = await _failed()
    # 서버가 꺼져 있어 한 번도 집지 못한 예약
    missed = await _given()
    waiting = await _registered()
    last_attempt = _SEND_AT + timedelta(days=2, hours=2)

    await _service().expire_schedules(last_attempt)
    assert (await _saved(failed)).status == SendState.FAIL_RETRY

    await _service().expire_schedules(last_attempt + timedelta(minutes=10))
    # 넣은 예약은 결과를 기다린다
    expected = [SendState.FAIL, SendState.FAIL, SendState.WAIT]
    rows = (failed, missed, waiting)
    assert [(await _saved(row)).status for row in rows] == expected
    assert [await _state(row) for row in rows] == [(state, _SEND_DATE) for state in expected]
    assert await _logs() == [("SEND", "FAIL", None)] * 2


async def test_expire_restores_unclaimed_row_found_in_msghub() -> None:
    schedule = await _given()
    await _msghub_row(schedule, "request")

    await _service().expire_schedules(_SEND_AT + timedelta(days=5))

    saved = await _saved(schedule)
    assert saved.status == SendState.WAIT
    assert saved.msghub_registered_at is not None
    # 발송예약 그대로라 이력을 남기지 않는다
    assert await _logs() == []


async def test_expire_leaves_row_claimed_while_reading(mocker: MockerFixture) -> None:
    schedule = await _given()
    find = MsgHubClient.find_registered_client_keys

    async def _claim_while_reading(
        client: MsgHubClient, client_keys: list[str], months: list[date]
    ) -> set[str]:
        await FollowUpReportSendSchedule.filter(id=schedule.id).update(claimed_at=_SEND_AT)
        return await find(client, client_keys, months)

    mocker.patch.object(MsgHubClient, "find_registered_client_keys", _claim_while_reading)

    await _service().expire_schedules(_SEND_AT + timedelta(days=5))

    assert (await _saved(schedule)).status == SendState.WAIT
    assert await _logs() == []


async def test_run_cycle_without_template_tries_nine_times_then_fails() -> None:
    schedule = await _given()
    await Notification.all().delete()

    for day in range(3):
        for hour in range(3):
            attempt = _SEND_AT + timedelta(days=day, hours=hour)
            await _service().run_cycle(attempt)
            # 실패 시각은 실제 시계로 남아, 시험에서는 넣은 시각으로 맞춘다
            await FollowUpReportSendSchedule.filter(status=SendState.FAIL_RETRY).update(
                updated_at=attempt
            )
            await _service().run_cycle(attempt + timedelta(minutes=10))

    statuses = [row.status for row in await _rows(schedule)]
    assert statuses == [SendState.FAIL_RETRY] * 8 + [SendState.FAIL]
    assert await _state(schedule) == (SendState.FAIL, _SEND_DATE)
    assert await _keys() == []


async def test_run_cycle_step_error_does_not_stop_next_steps(mocker: MockerFixture) -> None:
    schedule = await _given()
    mocker.patch.object(
        FollowUpReportRepository,
        "find_unconfirmed_send_schedules",
        side_effect=RuntimeError("DB 오류"),
    )

    await _service().run_cycle(_SEND_AT)

    assert await _keys() == [_key(schedule)]


async def test_run_cycle_disabled_does_nothing() -> None:
    failed, registered = await _failed(), await _registered()

    await _service(enabled=False).run_cycle(_SEND_AT + timedelta(days=5))

    assert (await _saved(failed)).status == SendState.FAIL_RETRY
    assert (await _saved(registered)).status == SendState.WAIT


def test_client_key_with_largest_number_fits_msghub_column() -> None:
    # 가장 긴 환경 이름과 id 칸(BIGINT)의 가장 큰 값. UMS_MSG.CLIENT_KEY 는 40자까지다
    assert len(follow_up_alimtalk_client_key("local", 2**63 - 1)) <= 40
