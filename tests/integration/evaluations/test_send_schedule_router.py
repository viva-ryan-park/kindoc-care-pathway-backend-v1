"""유소견 발송일 지정·변경·취소 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    Notification,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
)
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.logins import post_login

_TODAY = datetime.now(KST).date()
_TEMPLATE_CODE = "EVAL_SEND"


@pytest.fixture(autouse=True)
async def _notification() -> Notification:
    """유소견 알림톡 템플릿 행. 사용자가 넣는 행과 같은 종류·채널이다."""
    return await Notification.create(
        template_code=_TEMPLATE_CODE,
        body="",
        msg_type="EVALUATION_SEND_SCHEDULE",
        send_type="KAKAO",
        data={},
    )


def _client_key(schedule_id: int) -> str:
    return f"evs-test-{schedule_id}"


async def _ums_rows() -> list[tuple[str, str]]:
    return [(row.client_key, row.msg_status) for row in await UmsMsg.all().order_by("client_key")]


def _url(dispatch: CheckupResultDispatch, evaluation_id: int, *, cancel: bool = False) -> str:
    path = (
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}"
        f"/evaluations/{evaluation_id}/send-schedule"
    )
    return f"{path}/cancel" if cancel else path


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _admin_headers(client: AsyncClient) -> tuple[Account, dict[str, str]]:
    admin = await create_account(account_role=AccountRole.ADMIN)
    return admin, await _headers(client, admin)


async def _given(
    state: EvaluationState = EvaluationState.AI_CONFIRM, *, items: int = 1
) -> tuple[CheckupResultDispatch, list[CheckupResultEvaluation]]:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_state=state)
    dispatch.evaluation_state = state
    evaluations = [
        await CheckupResultEvaluation.create(
            dispatch=dispatch,
            small_checkup=await create_small_checkup(),
            level=EvaluationLevel.HIGH,
        )
        for _ in range(items)
    ]
    return dispatch, evaluations


async def _given_schedule(
    dispatch: CheckupResultDispatch,
    evaluation: CheckupResultEvaluation,
    status: EvaluationSendStatus,
    send_date: date = date(2026, 12, 24),
) -> CheckupResultEvaluationSendSchedule:
    schedule = await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch,
        small_checkup_id=evaluation.small_checkup_id,
        send_date=send_date,
        status=status,
    )
    if status == EvaluationSendStatus.RESERVED:
        # 예약 중인 줄은 메시지허브에 ready 줄이 있다
        await UmsMsg.create(
            client_key=_client_key(schedule.id),
            traffic_type="normal",
            msg_status="ready",
            req_date=datetime(2026, 12, 24, 5, 0, tzinfo=UTC),
            template_code=_TEMPLATE_CODE,
            phone=dispatch.target_phone,
        )
    return schedule


async def _set(
    client: AsyncClient,
    headers: dict[str, str],
    dispatch: CheckupResultDispatch,
    evaluation_id: int,
    send_date: date,
) -> Response:
    return await client.post(
        _url(dispatch, evaluation_id), headers=headers, json={"sendDate": send_date.isoformat()}
    )


async def _schedules(dispatch: CheckupResultDispatch) -> list[tuple[Any, ...]]:
    rows = await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id).order_by("id")
    return [(row.small_checkup_id, row.send_date, row.status, row.account_id) for row in rows]


async def _states(dispatch: CheckupResultDispatch) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch.id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def test_set_send_schedule_reserves_and_moves_to_sending(client: AsyncClient) -> None:
    admin, headers = await _admin_headers(client)
    dispatch, (first, _second) = await _given(items=2)

    response = await _set(client, headers, dispatch, first.id, _TODAY)

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "evaluationId": first.id,
        "sendDate": _TODAY.isoformat(),
        "sendState": "RESERVED",
    }
    assert await _schedules(dispatch) == [
        (first.small_checkup_id, _TODAY, EvaluationSendStatus.RESERVED, admin.id)
    ]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == EvaluationState.SENDING
    # 발송일은 작성자를 바꾸지 않고 유소견 수정 시각만 채운다
    assert (saved.account_id, saved.evaluation_edited_at is not None) == (None, True)
    assert await _states(dispatch) == [("SENDING", admin.id)]


async def test_set_send_schedule_again_cancels_old_and_creates_new(client: AsyncClient) -> None:
    admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED, _TODAY)
    later = _TODAY + timedelta(days=3)

    response = await _set(client, headers, dispatch, evaluation.id, later)

    assert response.status_code == 200
    small_checkup_id = evaluation.small_checkup_id
    assert await _schedules(dispatch) == [
        (small_checkup_id, _TODAY, EvaluationSendStatus.CANCEL, None),
        (small_checkup_id, later, EvaluationSendStatus.RESERVED, admin.id),
    ]
    # 상태가 그대로면 이력을 남기지 않는다
    assert await _states(dispatch) == []


async def test_set_send_schedule_after_success_reserves_again(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.ALL_SENT)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.SUCCESS)

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 200
    statuses = [row[2] for row in await _schedules(dispatch)]
    # 끝난 줄은 그대로 두고 새 예약을 쌓는다
    assert statuses == [EvaluationSendStatus.SUCCESS, EvaluationSendStatus.RESERVED]
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_state == "SENDING"


async def test_set_send_schedule_past_date_returns_400(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY - timedelta(days=1))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "EVALUATION_SEND_DATE_INVALID"
    # 운영이 아닌 환경(테스트)은 오늘부터다
    assert response.json()["error"]["details"] == [{"earliestSendDate": _TODAY.isoformat()}]
    assert await _schedules(dispatch) == []


@pytest.mark.parametrize(
    "state",
    [
        EvaluationState.REGISTERED,
        EvaluationState.AI_PROCESSING,
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_FAILURE,
    ],
)
async def test_set_send_schedule_before_confirm_returns_409(
    client: AsyncClient, state: EvaluationState
) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(state)

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_NOT_SCHEDULABLE"
    assert await _schedules(dispatch) == []


async def test_set_send_schedule_other_or_unjudged_evaluation_returns_404(
    client: AsyncClient,
) -> None:
    _, headers = await _admin_headers(client)
    dispatch, _ = await _given()
    _, (other,) = await _given()
    unjudged = await CheckupResultEvaluation.create(
        dispatch=dispatch, small_checkup=await create_small_checkup(), level=None
    )

    other_response = await _set(client, headers, dispatch, other.id, _TODAY)
    unjudged_response = await _set(client, headers, dispatch, unjudged.id, _TODAY)

    for response in (other_response, unjudged_response):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "EVALUATION_NOT_FOUND"
    assert await _schedules(dispatch) == []


async def test_set_send_schedule_other_center_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=own.id)
    dispatch, (evaluation,) = await _given()

    response = await _set(client, await _headers(client, user), dispatch, evaluation.id, _TODAY)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"


async def test_set_send_schedule_hospital_user_own_center(client: AsyncClient) -> None:
    own = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=own.id)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=own)
    )
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=EvaluationState.AI_CONFIRM
    )
    evaluation = await CheckupResultEvaluation.create(
        dispatch=dispatch, small_checkup=await create_small_checkup(), level=EvaluationLevel.LOW
    )

    response = await _set(client, await _headers(client, user), dispatch, evaluation.id, _TODAY)

    assert response.status_code == 200
    assert (await _schedules(dispatch))[0][3] == user.id


async def test_set_send_schedule_unknown_result_returns_404(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)

    response = await client.post(
        "/api/v1/checkup-results/999999/evaluations/1/send-schedule",
        headers=headers,
        json={"sendDate": _TODAY.isoformat()},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_set_send_schedule_invalid_body_returns_400(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()

    response = await client.post(
        _url(dispatch, evaluation.id), headers=headers, json={"sendDate": "2026-13-01"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_cancel_send_schedule_cancels_and_keeps_sending(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED, _TODAY)

    response = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "evaluationId": evaluation.id,
        "sendDate": _TODAY.isoformat(),
        "sendState": "CANCEL",
    }
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.CANCEL]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    # 줄이 남아 있으므로 발송 중을 지킨다 (예약한 적이 있으면 발송 관리 중)
    assert saved.evaluation_state == EvaluationState.SENDING
    assert saved.evaluation_edited_at is not None
    assert await _states(dispatch) == []


async def test_cancel_send_schedule_moves_all_sent_to_sending(client: AsyncClient) -> None:
    admin, headers = await _admin_headers(client)
    dispatch, (sent, other) = await _given(EvaluationState.ALL_SENT, items=2)
    await _given_schedule(dispatch, sent, EvaluationSendStatus.SUCCESS)
    await _given_schedule(dispatch, other, EvaluationSendStatus.RESERVED)

    response = await client.post(_url(dispatch, other.id, cancel=True), headers=headers)

    assert response.status_code == 200
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_state == "SENDING"
    assert await _states(dispatch) == [("SENDING", admin.id)]


@pytest.mark.parametrize("status", [None, EvaluationSendStatus.SUCCESS, EvaluationSendStatus.FAIL])
async def test_cancel_send_schedule_without_reserved_returns_409(
    client: AsyncClient, status: EvaluationSendStatus | None
) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    if status is not None:
        await _given_schedule(dispatch, evaluation, status)

    response = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_SEND_NOT_RESERVED"
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_edited_at is None


async def test_cancel_send_schedule_before_confirm_returns_409(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.AI_SUCCESS)

    response = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_NOT_SCHEDULABLE"


async def test_send_schedule_no_token_returns_401(client: AsyncClient) -> None:
    set_response = await client.post(
        "/api/v1/checkup-results/1/evaluations/1/send-schedule", json={"sendDate": "2026-12-24"}
    )
    cancel_response = await client.post(
        "/api/v1/checkup-results/1/evaluations/1/send-schedule/cancel"
    )

    assert (set_response.status_code, cancel_response.status_code) == (401, 401)


async def test_set_send_schedule_registers_alimtalk_in_msghub(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    send_date = _TODAY + timedelta(days=3)

    response = await _set(client, headers, dispatch, evaluation.id, send_date)

    assert response.status_code == 200, response.text
    schedule = await CheckupResultEvaluationSendSchedule.get(dispatch_id=dispatch.id)
    row = await UmsMsg.get(client_key=_client_key(schedule.id))
    checkup_result = await dispatch.checkup_result
    center = await checkup_result.center
    small_checkup = await evaluation.small_checkup
    # 고른 날 14:00(KST) = 같은 날 05:00(UTC)
    assert (row.msg_status, row.template_code, row.phone, row.req_date) == (
        "ready",
        _TEMPLATE_CODE,
        "01012345678",
        datetime.combine(send_date, datetime.min.time(), tzinfo=UTC) + timedelta(hours=5),
    )
    assert json.loads(row.kv_json or "") == {
        "name": "홍길동",
        "confirm_date": "2026-12-01",
        "center_name": center.name_kor,
        "center_tel": center.tel,
        "evaluation_checkup": small_checkup.name,
        "hospital_additional_list": f"adoc.test/hospital/list/{center.code}?",
    }


async def test_set_send_schedule_again_replaces_msghub_row(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    old = await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 200, response.text
    new = await CheckupResultEvaluationSendSchedule.get(
        dispatch_id=dispatch.id, status=EvaluationSendStatus.RESERVED
    )
    assert new.id != old.id
    assert await _ums_rows() == [(_client_key(new.id), "ready")]


async def test_set_send_schedule_when_old_row_taken_returns_409(client: AsyncClient) -> None:
    # 메시지허브가 이미 가져간 알림톡은 바꾸지 않는다
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    old = await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)
    await UmsMsg.filter(client_key=_client_key(old.id)).update(msg_status="request")

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_SEND_ALREADY_PROCESSING"
    assert await _schedules(dispatch) == [
        (evaluation.small_checkup_id, date(2026, 12, 24), EvaluationSendStatus.RESERVED, None)
    ]
    assert await _ums_rows() == [(_client_key(old.id), "request")]


async def test_send_schedule_claimed_row_returns_409(client: AsyncClient) -> None:
    # 메시지허브에 넣으려고 집은 예약은 바꾸거나 취소하지 않는다
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    old = await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)
    await CheckupResultEvaluationSendSchedule.filter(id=old.id).update(claimed_at=datetime.now(UTC))

    changed = await _set(client, headers, dispatch, evaluation.id, _TODAY)
    cancelled = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    for response in (changed, cancelled):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "EVALUATION_SEND_ALREADY_PROCESSING"
        assert response.json()["error"]["details"] == [{"evaluationId": evaluation.id}]
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.RESERVED]
    assert await _ums_rows() == [(_client_key(old.id), "ready")]


async def test_set_send_schedule_after_fail_retry_keeps_failed_row(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.FAIL_RETRY)

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 200, response.text
    # 넣지 못한 줄은 이력으로 남는다
    assert [row[2] for row in await _schedules(dispatch)] == [
        EvaluationSendStatus.FAIL_RETRY,
        EvaluationSendStatus.RESERVED,
    ]


async def test_cancel_send_schedule_cancels_fail_retry(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.FAIL_RETRY)

    response = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["data"]["sendState"] == "CANCEL"
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.CANCEL]


async def test_set_send_schedule_without_template_returns_502(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    await Notification.all().delete()

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "EVALUATION_SEND_MSGHUB_FAILED"
    assert await _schedules(dispatch) == []
    assert await _states(dispatch) == []
    assert await _ums_rows() == []


async def test_set_send_schedule_without_consent_skips_msghub(client: AsyncClient) -> None:
    # 정보제공동의하지 않은 결과는 알림톡을 보내지 않는다
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    await CheckupResultDispatch.filter(id=dispatch.id).update(is_third_party=False)

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 200, response.text
    assert len(await _schedules(dispatch)) == 1
    assert await _ums_rows() == []


async def test_cancel_send_schedule_deletes_msghub_row(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)

    response = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    assert response.status_code == 200, response.text
    assert await _ums_rows() == []


async def test_cancel_send_schedule_when_row_taken_returns_409(client: AsyncClient) -> None:
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    reserved = await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)
    await UmsMsg.filter(client_key=_client_key(reserved.id)).update(msg_status="request")

    response = await client.post(_url(dispatch, evaluation.id, cancel=True), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_SEND_ALREADY_PROCESSING"
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.RESERVED]
    assert await _ums_rows() == [(_client_key(reserved.id), "request")]


async def test_set_send_schedule_uses_latest_template(client: AsyncClient) -> None:
    # 템플릿 행이 여럿이면 마지막에 넣은 행을 쓴다
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given()
    await Notification.create(
        template_code="EVAL_SEND_V2",
        body="",
        msg_type="EVALUATION_SEND_SCHEDULE",
        send_type="KAKAO",
        data={},
    )

    response = await _set(client, headers, dispatch, evaluation.id, _TODAY)

    assert response.status_code == 200, response.text
    assert [row.template_code for row in await UmsMsg.all()] == ["EVAL_SEND_V2"]
