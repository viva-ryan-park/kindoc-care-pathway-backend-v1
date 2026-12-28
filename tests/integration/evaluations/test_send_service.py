"""유소견 안내 알림톡 발송 작업 통합 테스트 — 예약을 집어 메시지허브에 넣기까지.

메시지허브 표는 같은 테스트 DB 에 있다. 실제 알림톡은 나가지 않는다.
"""

import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from pytest_mock import MockerFixture

from app.db.models import (
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluationSendSchedule,
    Notification,
)
from app.enums.checkup_results import EvaluationSendStatus, EvaluationState
from app.evaluations.repository import EvaluationRepository
from app.evaluations.service import EvaluationSendService
from app.integrations.msghub.client import MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_checkup_result_evaluation_send_schedule,
)

pytestmark = pytest.mark.usefixtures("app")

_SEND_DATE = date(2026, 12, 24)
_SEND_AT = datetime(2026, 12, 24, 14, 0, tzinfo=KST).astimezone(UTC)
_TEMPLATE_CODE = "EVAL_SEND"


@pytest.fixture(autouse=True)
async def _notification(app: FastAPI) -> Notification:
    return await Notification.create(
        template_code=_TEMPLATE_CODE,
        body="",
        msg_type="EVALUATION_SEND_SCHEDULE",
        send_type="KAKAO",
        data={},
    )


def _service(*, enabled: bool = True) -> EvaluationSendService:
    return EvaluationSendService(
        EvaluationRepository(),
        MsgHubClient(enabled=enabled),
        environment="test",
        adoc_web_url="https://adoc.test",
        send_time=time(14, 0),
    )


def _key(schedule: CheckupResultEvaluationSendSchedule) -> str:
    return f"evs-test-{schedule.id}"


async def _given(
    send_date: date = _SEND_DATE, status: EvaluationSendStatus = EvaluationSendStatus.RESERVED
) -> CheckupResultEvaluationSendSchedule:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=EvaluationState.SENDING, is_third_party=True
    )
    return await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, send_date=send_date, status=status
    )


async def _claim(schedule: CheckupResultEvaluationSendSchedule, claimed_at: datetime) -> None:
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(claimed_at=claimed_at)


async def _saved(
    schedule: CheckupResultEvaluationSendSchedule,
) -> CheckupResultEvaluationSendSchedule:
    return await CheckupResultEvaluationSendSchedule.get(id=schedule.id)


async def _keys() -> list[str]:
    return [row.client_key for row in await UmsMsg.all().order_by("client_key")]


async def test_register_due_schedules_sends_now_with_current_values() -> None:
    schedule = await _given()
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    # 예약한 뒤 고친 이름과 전화번호로 나간다
    await CheckupResult.filter(id=dispatch.checkup_result_id).update(target_name="김바뀜")
    await CheckupResultDispatch.filter(id=dispatch.id).update(target_phone="01099998888")

    await _service().register_due_schedules(_SEND_AT)

    row = await UmsMsg.get(client_key=_key(schedule))
    assert (row.msg_status, row.template_code, row.phone) == (
        "ready",
        _TEMPLATE_CODE,
        "01099998888",
    )
    assert json.loads(row.kv_json or "")["name"] == "김바뀜"
    saved = await _saved(schedule)
    assert saved.status == EvaluationSendStatus.RESERVED
    assert saved.claimed_at is not None
    assert saved.msghub_registered_at is not None
    assert abs(row.req_date - saved.msghub_registered_at) < timedelta(seconds=1)
    # 상세의 "상태가 바뀐 시각"은 예약한 때 그대로다
    assert saved.updated_at == schedule.updated_at


@pytest.mark.parametrize(
    ("send_date", "is_sent"),
    [
        (date(2026, 12, 21), False),
        (date(2026, 12, 22), True),
        (date(2026, 12, 24), True),
        (date(2026, 12, 25), False),
    ],
)
async def test_register_due_schedules_takes_three_days(send_date: date, is_sent: bool) -> None:
    schedule = await _given(send_date)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == ([_key(schedule)] if is_sent else [])


async def test_register_due_schedules_skips_closed_and_claimed() -> None:
    await _given(status=EvaluationSendStatus.CANCEL)
    await _claim(await _given(), _SEND_AT)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == []


async def test_register_due_schedules_outside_attempt_time_does_nothing() -> None:
    schedule = await _given()

    await _service().register_due_schedules(_SEND_AT + timedelta(minutes=10))

    assert await _keys() == []
    assert (await _saved(schedule)).claimed_at is None


async def test_register_due_schedules_disabled_does_not_claim() -> None:
    schedule = await _given()

    await _service(enabled=False).register_due_schedules(_SEND_AT)

    assert (await _saved(schedule)).claimed_at is None


async def test_register_due_schedules_on_two_servers_sends_once(mocker: MockerFixture) -> None:
    schedules = [await _given() for _ in range(3)]
    register = mocker.spy(MsgHubClient, "register")

    await asyncio.gather(
        _service().register_due_schedules(_SEND_AT), _service().register_due_schedules(_SEND_AT)
    )

    assert await _keys() == sorted(_key(schedule) for schedule in schedules)
    assert register.await_count == 3


async def test_register_due_schedules_without_consent_cancels() -> None:
    schedule = await _given()
    await CheckupResultDispatch.filter(id=schedule.dispatch_id).update(is_third_party=False)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == []
    saved = await _saved(schedule)
    assert saved.status == EvaluationSendStatus.CANCEL
    assert saved.updated_at > schedule.updated_at


async def test_register_due_schedules_without_template_marks_fail_retry() -> None:
    schedule = await _given()
    await Notification.all().delete()

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == []
    assert (await _saved(schedule)).status == EvaluationSendStatus.FAIL_RETRY
    dispatch = await CheckupResultDispatch.get(id=schedule.dispatch_id)
    assert dispatch.evaluation_state == EvaluationState.SENDING
    assert dispatch.evaluation_edited_at is None
    # 상태가 그대로면 이력을 남기지 않는다
    assert await CheckupResultDispatchStateLog.all().count() == 0


@pytest.mark.parametrize("error", [MsgHubRequestError("register"), RuntimeError("예상 못 한 오류")])
async def test_register_due_schedules_error_keeps_claim_and_sends_next(
    mocker: MockerFixture, error: Exception
) -> None:
    first, second = await _given(), await _given()
    register = MsgHubClient.register
    calls = 0

    async def _fail_first(client: MsgHubClient, message: MsgHubMessage) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise error
        return await register(client, message)

    mocker.patch.object(MsgHubClient, "register", _fail_first)

    await _service().register_due_schedules(_SEND_AT)

    assert await _keys() == [_key(second)]
    # 들어갔는지 몰라 집은 채로 둔다
    saved = await _saved(first)
    assert saved.status == EvaluationSendStatus.RESERVED
    assert saved.claimed_at is not None
    assert saved.msghub_registered_at is None


async def test_confirm_claimed_schedules_checks_msghub() -> None:
    claimed_at = _SEND_AT
    found, logged, missing = await _given(), await _given(), await _given()
    for schedule in (found, logged, missing):
        await _claim(schedule, claimed_at)
    db = UmsMsg._meta.db
    row: dict[str, Any] = {
        "traffic_type": "normal",
        "req_date": _SEND_AT,
        "template_code": _TEMPLATE_CODE,
    }
    # 이미 결과까지 받아 로그 테이블로 옮겨진 줄도 들어간 것이다
    await UmsMsg.create(client_key=_key(logged), msg_status="complete", **row)
    await db.execute_script("CREATE TABLE `UMS_LOG_202612` LIKE `UMS_MSG`")
    try:
        await db.execute_script("INSERT INTO `UMS_LOG_202612` SELECT * FROM `UMS_MSG`")
        await UmsMsg.all().delete()
        await UmsMsg.create(client_key=_key(found), msg_status="request", **row)

        await _service().confirm_claimed_schedules(_SEND_AT + timedelta(minutes=10))
    finally:
        await db.execute_script("DROP TABLE `UMS_LOG_202612`")

    for schedule in (found, logged):
        saved = await _saved(schedule)
        assert saved.status == EvaluationSendStatus.RESERVED
        assert saved.msghub_registered_at == claimed_at
    assert (await _saved(missing)).status == EvaluationSendStatus.FAIL_RETRY


async def test_confirm_claimed_schedules_leaves_row_just_claimed() -> None:
    schedule = await _given()
    await _claim(schedule, _SEND_AT)

    await _service().confirm_claimed_schedules(_SEND_AT + timedelta(minutes=4))

    assert (await _saved(schedule)).status == EvaluationSendStatus.RESERVED


async def test_confirm_claimed_schedules_leaves_registered_row() -> None:
    schedule = await _given()
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        claimed_at=_SEND_AT, msghub_registered_at=_SEND_AT
    )

    await _service().confirm_claimed_schedules(_SEND_AT + timedelta(minutes=10))

    assert (await _saved(schedule)).status == EvaluationSendStatus.RESERVED


async def test_confirm_claimed_schedules_read_error_waits_next_cycle(
    mocker: MockerFixture,
) -> None:
    schedule = await _given()
    await _claim(schedule, _SEND_AT)
    mocker.patch.object(
        MsgHubClient, "find_registered_client_keys", side_effect=MsgHubRequestError("read")
    )

    await _service().confirm_claimed_schedules(_SEND_AT + timedelta(minutes=10))

    saved = await _saved(schedule)
    assert (saved.status, saved.msghub_registered_at) == (EvaluationSendStatus.RESERVED, None)


async def test_confirm_claimed_schedules_one_error_does_not_stop_others(
    mocker: MockerFixture,
) -> None:
    first, second = await _given(), await _given()
    for schedule in (first, second):
        await _claim(schedule, _SEND_AT)
    finish = EvaluationRepository.finish_send_schedule

    async def _fail_first(
        repository: EvaluationRepository, schedule_id: int, status: EvaluationSendStatus
    ) -> bool:
        if schedule_id == first.id:
            raise RuntimeError("DB 오류")
        return await finish(repository, schedule_id, status)

    mocker.patch.object(EvaluationRepository, "finish_send_schedule", _fail_first)

    await _service().confirm_claimed_schedules(_SEND_AT + timedelta(minutes=10))

    assert (await _saved(first)).status == EvaluationSendStatus.RESERVED
    assert (await _saved(second)).status == EvaluationSendStatus.FAIL_RETRY


async def test_confirm_claimed_schedules_disabled_does_nothing() -> None:
    schedule = await _given()
    await _claim(schedule, _SEND_AT)

    await _service(enabled=False).confirm_claimed_schedules(_SEND_AT + timedelta(minutes=10))

    assert (await _saved(schedule)).status == EvaluationSendStatus.RESERVED
