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


def test_client_key_with_largest_number_fits_msghub_column() -> None:
    # 가장 긴 환경 이름과 id 칸(BIGINT)의 가장 큰 값. UMS_MSG.CLIENT_KEY 는 40자까지다
    assert len(follow_up_alimtalk_client_key("local", 2**63 - 1)) <= 40
