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
    SmallCheckup,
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
    return f"pw1-evs-test-{schedule.id}"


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
    result = await CheckupResult.get(id=dispatch.checkup_result_id).select_related("center")
    small_checkup = await SmallCheckup.get(id=schedule.small_checkup_id)
    assert json.loads(row.kv_json or "") == {
        "name": "김바뀜",
        "confirm_date": "2026-12-01",
        "center_name": result.center.name_kor,
        "center_tel": result.center.tel,
        "evaluation_checkup": small_checkup.name,
        "hospital_additional_list": f"adoc.test/hospital/list/{result.center.code}?",
    }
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


async def test_other_service_message_with_same_number_is_not_taken_as_ours() -> None:
    schedule = await _given()
    # 같은 메시지허브를 쓰는 다른 서비스가 같은 환경, 같은 번호로 넣어 이미 나간 알림톡
    await UmsMsg.create(
        client_key=f"evs-test-{schedule.id}",
        traffic_type="normal",
        req_date=_SEND_AT,
        msg_status="complete",
        template_code=_TEMPLATE_CODE,
        done_code="10000",
    )

    await _service().run_cycle(_SEND_AT)
    await _service().run_cycle(_SEND_AT + timedelta(minutes=10))

    # 우리 알림톡도 들어가고, 다른 서비스의 결과를 우리 결과로 읽지 않는다
    assert (await UmsMsg.get(client_key=_key(schedule))).msg_status == "ready"
    assert (await _saved(schedule)).status == EvaluationSendStatus.RESERVED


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


async def test_register_due_schedules_uses_latest_template() -> None:
    # 템플릿 행이 여럿이면 마지막에 넣은 행을 쓴다
    await _given()
    await Notification.create(
        template_code="EVAL_SEND_V2",
        body="",
        msg_type="EVALUATION_SEND_SCHEDULE",
        send_type="KAKAO",
        data={},
    )

    await _service().register_due_schedules(_SEND_AT)

    assert [row.template_code for row in await UmsMsg.all()] == ["EVAL_SEND_V2"]


@pytest.mark.parametrize("has_row", [False, True])
async def test_register_due_schedules_without_template_marks_fail_retry(has_row: bool) -> None:
    schedule = await _given()
    if has_row:
        # 행은 있는데 템플릿 코드가 비어 있다
        await Notification.all().update(template_code="")
    else:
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


async def _registered(
    dispatch: CheckupResultDispatch | None = None,
) -> CheckupResultEvaluationSendSchedule:
    """메시지허브에 넣고 결과를 기다리는 예약."""
    schedule = (
        await _given()
        if dispatch is None
        else await create_checkup_result_evaluation_send_schedule(
            dispatch=dispatch, send_date=_SEND_DATE
        )
    )
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        claimed_at=_SEND_AT, msghub_registered_at=_SEND_AT
    )
    return schedule


async def _msghub_row(
    schedule: CheckupResultEvaluationSendSchedule, status: str, done_code: str | None = None
) -> None:
    await UmsMsg.create(
        client_key=_key(schedule),
        traffic_type="normal",
        req_date=_SEND_AT,
        msg_status=status,
        template_code=_TEMPLATE_CODE,
        done_code=done_code,
    )


async def _failed(
    failed_at: datetime = _SEND_AT, send_date: date = _SEND_DATE
) -> CheckupResultEvaluationSendSchedule:
    """메시지허브에 넣지 못한 발송실패(재시도)."""
    schedule = await _given(send_date)
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        status=EvaluationSendStatus.FAIL_RETRY, claimed_at=failed_at, updated_at=failed_at
    )
    return schedule


async def _rows(
    schedule: CheckupResultEvaluationSendSchedule,
) -> list[CheckupResultEvaluationSendSchedule]:
    return await CheckupResultEvaluationSendSchedule.filter(
        dispatch_id=schedule.dispatch_id, small_checkup_id=schedule.small_checkup_id
    ).order_by("id")


async def test_read_send_results_finishes_and_derives_state_as_system() -> None:
    success, fail, waiting = await _registered(), await _registered(), await _registered()
    await _msghub_row(success, "complete", "10000")
    await _msghub_row(fail, "complete", "32120")
    await _msghub_row(waiting, "request")

    await _service().read_send_results(_SEND_AT)

    assert [(await _saved(row)).status for row in (success, fail, waiting)] == [
        EvaluationSendStatus.SUCCESS,
        EvaluationSendStatus.FAIL,
        EvaluationSendStatus.RESERVED,
    ]
    states = [
        (await CheckupResultDispatch.get(id=row.dispatch_id)).evaluation_state
        for row in (success, fail, waiting)
    ]
    assert states == [EvaluationState.ALL_SENT, EvaluationState.SENDING, EvaluationState.SENDING]
    # 결과 반영은 유소견 수정 시각을 채우지 않는다
    sent = await CheckupResultDispatch.get(id=success.dispatch_id)
    assert sent.evaluation_edited_at is None
    log = await CheckupResultDispatchStateLog.get()
    assert (log.dispatch_id, log.state, log.account_id) == (
        success.dispatch_id,
        EvaluationState.ALL_SENT,
        None,
    )


async def test_read_send_results_keeps_sending_until_all_items_sent() -> None:
    first = await _registered()
    second = await _registered(await CheckupResultDispatch.get(id=first.dispatch_id))
    await _msghub_row(first, "complete", "10000")

    await _service().read_send_results(_SEND_AT)
    before = await CheckupResultDispatch.get(id=first.dispatch_id)
    assert before.evaluation_state == EvaluationState.SENDING

    await _msghub_row(second, "complete", "10000")
    await _service().read_send_results(_SEND_AT)
    after = await CheckupResultDispatch.get(id=first.dispatch_id)
    assert after.evaluation_state == EvaluationState.ALL_SENT


async def test_read_send_results_error_waits_next_cycle(mocker: MockerFixture) -> None:
    schedule = await _registered()
    mocker.patch.object(MsgHubClient, "find_results", side_effect=MsgHubRequestError("read"))

    await _service().read_send_results(_SEND_AT)

    assert (await _saved(schedule)).status == EvaluationSendStatus.RESERVED


async def test_read_send_results_one_error_does_not_stop_others(mocker: MockerFixture) -> None:
    first, second = await _registered(), await _registered()
    for schedule in (first, second):
        await _msghub_row(schedule, "complete", "10000")
    finish = EvaluationRepository.finish_send_schedule

    async def _fail_first(
        repository: EvaluationRepository, schedule_id: int, status: EvaluationSendStatus
    ) -> bool:
        if schedule_id == first.id:
            raise RuntimeError("DB 오류")
        return await finish(repository, schedule_id, status)

    mocker.patch.object(EvaluationRepository, "finish_send_schedule", _fail_first)

    await _service().read_send_results(_SEND_AT)

    assert (await _saved(first)).status == EvaluationSendStatus.RESERVED
    assert (await _saved(second)).status == EvaluationSendStatus.SUCCESS


async def test_retry_failed_schedules_creates_system_schedule_next_attempt() -> None:
    schedule = await _failed()

    await _service().run_cycle(_SEND_AT + timedelta(hours=1))

    failed, replacement = await _rows(schedule)
    assert failed.status == EvaluationSendStatus.FAIL_RETRY
    assert (replacement.status, replacement.send_date, replacement.account_id) == (
        EvaluationSendStatus.RESERVED,
        _SEND_DATE,
        None,
    )
    # 같은 바퀴에 새 키로 넣는다
    assert replacement.msghub_registered_at is not None
    assert await _keys() == [_key(replacement)]


@pytest.mark.parametrize(
    ("failed_at", "now"),
    [
        # 같은 시각에 실패한 줄은 다음 시각까지 기다린다
        (_SEND_AT + timedelta(minutes=1), _SEND_AT + timedelta(minutes=5)),
        # 넣는 시각이 아니다
        (_SEND_AT, _SEND_AT + timedelta(minutes=30)),
    ],
)
async def test_retry_failed_schedules_waits_next_attempt(
    failed_at: datetime, now: datetime
) -> None:
    schedule = await _failed(failed_at)

    await _service().retry_failed_schedules(now)

    assert len(await _rows(schedule)) == 1


@pytest.mark.parametrize("status", [EvaluationSendStatus.RESERVED, EvaluationSendStatus.CANCEL])
async def test_retry_failed_schedules_skips_item_staff_changed(
    status: EvaluationSendStatus,
) -> None:
    schedule = await _failed()
    # 담당자가 다시 지정했거나, 다시 지정한 예약을 취소했다
    await CheckupResultEvaluationSendSchedule.create(
        dispatch_id=schedule.dispatch_id,
        small_checkup_id=schedule.small_checkup_id,
        send_date=date(2026, 12, 30),
        status=status,
    )

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))

    assert len(await _rows(schedule)) == 2


async def test_retry_failed_schedules_on_two_servers_creates_once() -> None:
    schedule = await _failed()
    now = _SEND_AT + timedelta(hours=1)

    await asyncio.gather(
        _service().retry_failed_schedules(now), _service().retry_failed_schedules(now)
    )

    assert len(await _rows(schedule)) == 2


async def test_retry_failed_schedules_restores_row_found_in_msghub() -> None:
    schedule = await _failed()
    # 없다고 본 뒤에 들어갔다. 다시 넣으면 두 번 나간다
    await _msghub_row(schedule, "request")

    await _service().run_cycle(_SEND_AT + timedelta(hours=1))

    (saved,) = await _rows(schedule)
    assert saved.status == EvaluationSendStatus.RESERVED
    assert saved.msghub_registered_at == _SEND_AT
    assert await _keys() == [_key(schedule)]


async def test_retry_failed_schedules_read_error_does_nothing(mocker: MockerFixture) -> None:
    schedule = await _failed()
    mocker.patch.object(
        MsgHubClient, "find_registered_client_keys", side_effect=MsgHubRequestError("read")
    )

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))

    assert len(await _rows(schedule)) == 1


async def test_retry_failed_schedules_one_error_does_not_stop_others(
    mocker: MockerFixture,
) -> None:
    first, second = await _failed(), await _failed()
    create = EvaluationRepository.create_send_schedule

    async def _fail_first(
        repository: EvaluationRepository,
        dispatch_id: int,
        small_checkup_id: int,
        send_date: date,
        account_id: int | None,
    ) -> CheckupResultEvaluationSendSchedule:
        if dispatch_id == first.dispatch_id:
            raise RuntimeError("DB 오류")
        return await create(repository, dispatch_id, small_checkup_id, send_date, account_id)

    mocker.patch.object(EvaluationRepository, "create_send_schedule", _fail_first)

    await _service().retry_failed_schedules(_SEND_AT + timedelta(hours=1))

    assert (len(await _rows(first)), len(await _rows(second))) == (1, 2)


async def test_expire_schedules_fails_unsent_after_last_attempt() -> None:
    failed = await _failed()
    # 서버가 꺼져 있어 한 번도 집지 못한 예약
    missed = await _given()
    waiting = await _registered()
    last_attempt = _SEND_AT + timedelta(days=2, hours=2)

    await _service().expire_schedules(last_attempt)
    assert (await _saved(failed)).status == EvaluationSendStatus.FAIL_RETRY

    await _service().expire_schedules(last_attempt + timedelta(minutes=10))
    assert [(await _saved(row)).status for row in (failed, missed, waiting)] == [
        EvaluationSendStatus.FAIL,
        EvaluationSendStatus.FAIL,
        # 넣은 예약은 결과를 기다린다
        EvaluationSendStatus.RESERVED,
    ]


async def test_expire_schedules_keeps_replaced_row_as_history() -> None:
    schedule = await _failed()
    await CheckupResultEvaluationSendSchedule.create(
        dispatch_id=schedule.dispatch_id,
        small_checkup_id=schedule.small_checkup_id,
        send_date=_SEND_DATE,
        status=EvaluationSendStatus.SUCCESS,
    )

    await _service().expire_schedules(_SEND_AT + timedelta(days=5))

    assert [row.status for row in await _rows(schedule)] == [
        EvaluationSendStatus.FAIL_RETRY,
        EvaluationSendStatus.SUCCESS,
    ]


async def test_run_cycle_without_template_tries_nine_times_then_fails() -> None:
    schedule = await _given()
    await Notification.all().delete()

    for day in range(3):
        for hour in range(3):
            attempt = _SEND_AT + timedelta(days=day, hours=hour)
            await _service().run_cycle(attempt)
            # 실패 시각은 실제 시계로 남아, 시험에서는 넣은 시각으로 맞춘다
            await CheckupResultEvaluationSendSchedule.filter(
                status=EvaluationSendStatus.FAIL_RETRY, updated_at__lt=datetime.now(UTC)
            ).update(updated_at=attempt)
            await _service().run_cycle(attempt + timedelta(minutes=10))

    statuses = [row.status for row in await _rows(schedule)]
    assert statuses == [EvaluationSendStatus.FAIL_RETRY] * 8 + [EvaluationSendStatus.FAIL]
    assert await _keys() == []


async def test_run_cycle_step_error_does_not_stop_next_steps(mocker: MockerFixture) -> None:
    schedule = await _given()
    mocker.patch.object(
        EvaluationRepository, "find_unconfirmed_send_schedules", side_effect=RuntimeError("DB 오류")
    )

    await _service().run_cycle(_SEND_AT)

    assert await _keys() == [_key(schedule)]


async def test_run_cycle_disabled_does_nothing() -> None:
    failed, registered = await _failed(), await _registered()

    await _service(enabled=False).run_cycle(_SEND_AT + timedelta(days=5))

    assert (await _saved(failed)).status == EvaluationSendStatus.FAIL_RETRY
    assert (await _saved(registered)).status == EvaluationSendStatus.RESERVED
