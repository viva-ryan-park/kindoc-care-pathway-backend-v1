"""유소견 발송 예약 취소 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationCancelReason,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result_dispatch
from tests.logins import post_login

_TODAY = datetime.now(KST).date()


def _url(dispatch: CheckupResultDispatch, evaluation_id: int) -> str:
    return (
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}"
        f"/evaluations/{evaluation_id}/send-schedule/cancel"
    )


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
            small_checkup=await create_small_checkup(
                is_evaluation_use=True,
                evaluation_group="혈액",
                evaluation_group_display_name="혈액",
                evaluation_group_sort_order=1,
            ),
            level=EvaluationLevel.HIGH,
        )
        for _ in range(items)
    ]
    for evaluation in evaluations:
        await CheckupResultEvaluationState.create(
            dispatch=dispatch,
            small_checkup_id=evaluation.small_checkup_id,
            review_status=EvaluationReviewStatus.CONFIRMED,
        )
    return dispatch, evaluations


async def _given_schedule(
    dispatch: CheckupResultDispatch,
    evaluation: CheckupResultEvaluation,
    status: EvaluationSendStatus,
    send_date: date = date(2026, 12, 24),
) -> CheckupResultEvaluationSendSchedule:
    """예약 줄과, 그 줄에 맞춘 검사별 상태."""
    if status == EvaluationSendStatus.RESERVED:
        await CheckupResultEvaluationState.filter(
            dispatch_id=dispatch.id, small_checkup_id=evaluation.small_checkup_id
        ).update(send_status=EvaluationItemSendStatus.SCHEDULED, send_date=send_date)
    return await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch,
        small_checkup_id=evaluation.small_checkup_id,
        send_date=send_date,
        status=status,
    )


async def _schedules(dispatch: CheckupResultDispatch) -> list[tuple[Any, ...]]:
    rows = await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id).order_by("id")
    return [(row.small_checkup_id, row.send_date, row.status, row.account_id) for row in rows]


async def _states(dispatch: CheckupResultDispatch) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch.id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def test_cancel_send_schedule_cancels_and_keeps_sending(client: AsyncClient) -> None:
    admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    schedule = await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED, _TODAY)

    response = await client.post(
        _url(dispatch, evaluation.id),
        headers=headers,
        json={"currentActiveScheduleId": schedule.id},
    )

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
    state = await CheckupResultEvaluationState.get(dispatch_id=dispatch.id)
    assert (state.send_status, state.cancel_reason) == (
        EvaluationItemSendStatus.CANCELED,
        EvaluationCancelReason.DIRECT,
    )
    event = await CheckupResultEvaluationEvent.get(dispatch_id=dispatch.id)
    assert (event.event_type, event.account_id, event.detail) == (
        EvaluationEventType.CANCELED,
        admin.id,
        {"send_date": _TODAY.isoformat(), "reason": "DIRECT"},
    )


async def test_cancel_send_schedule_while_others_need_review(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.AI_SUCCESS)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)

    # 본문을 빼면 예약 번호를 대조하지 않는다
    response = await client.post(_url(dispatch, evaluation.id), headers=headers)

    assert response.status_code == 200, response.text
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == EvaluationState.AI_SUCCESS
    assert await _states(dispatch) == []


@pytest.mark.parametrize("seen_id", [None, 999999])
async def test_cancel_send_schedule_changed_by_other_returns_409(
    client: AsyncClient, seen_id: int | None
) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)

    response = await client.post(
        _url(dispatch, evaluation.id), headers=headers, json={"currentActiveScheduleId": seen_id}
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_SEND_SCHEDULE_CHANGED",
        [{"evaluationId": evaluation.id}],
    )
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.RESERVED]


async def test_cancel_send_schedule_checks_evaluation_and_center(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, _ = await _given(EvaluationState.SENDING)
    other_dispatch, (other,) = await _given(EvaluationState.SENDING)
    await _given_schedule(other_dispatch, other, EvaluationSendStatus.RESERVED)
    user = await create_account(
        account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )

    unknown = await client.post(_url(dispatch, other.id), headers=headers)
    denied = await client.post(_url(other_dispatch, other.id), headers=await _headers(client, user))

    assert [(r.status_code, r.json()["error"]["code"]) for r in (unknown, denied)] == [
        (404, "EVALUATION_NOT_FOUND"),
        (403, "CENTER_ACCESS_DENIED"),
    ]
    assert [row[2] for row in await _schedules(other_dispatch)] == [EvaluationSendStatus.RESERVED]


async def test_cancel_send_schedule_moves_all_sent_to_sending(client: AsyncClient) -> None:
    admin, headers = await _admin_headers(client)
    dispatch, (sent, other) = await _given(EvaluationState.ALL_SENT, items=2)
    await _given_schedule(dispatch, sent, EvaluationSendStatus.SUCCESS)
    await _given_schedule(dispatch, other, EvaluationSendStatus.RESERVED)

    response = await client.post(_url(dispatch, other.id), headers=headers)

    assert response.status_code == 200
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_state == "SENDING"
    assert await _states(dispatch) == [("SENDING", admin.id)]


@pytest.mark.parametrize(
    "status",
    [
        None,
        EvaluationSendStatus.SUCCESS,
        EvaluationSendStatus.FAIL,
        EvaluationSendStatus.FAIL_RETRY,
    ],
)
async def test_cancel_send_schedule_without_reserved_returns_409(
    client: AsyncClient, status: EvaluationSendStatus | None
) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    if status is not None:
        await _given_schedule(dispatch, evaluation, status)

    response = await client.post(_url(dispatch, evaluation.id), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_SEND_NOT_RESERVED"
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_edited_at is None


async def test_cancel_send_schedule_before_classification_returns_409(client: AsyncClient) -> None:
    _, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.AI_PROCESSING)

    response = await client.post(_url(dispatch, evaluation.id), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_NOT_SCHEDULABLE"


async def test_cancel_send_schedule_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post("/api/v1/checkup-results/1/evaluations/1/send-schedule/cancel")

    assert response.status_code == 401


async def test_cancel_send_schedule_claimed_row_returns_409(client: AsyncClient) -> None:
    # 메시지허브에 넣으려고 집은 예약은 취소하지 않는다
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    old = await _given_schedule(dispatch, evaluation, EvaluationSendStatus.RESERVED)
    await CheckupResultEvaluationSendSchedule.filter(id=old.id).update(claimed_at=datetime.now(UTC))

    response = await client.post(_url(dispatch, evaluation.id), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_SEND_ALREADY_PROCESSING"
    assert response.json()["error"]["details"] == [{"evaluationId": evaluation.id}]
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.RESERVED]


async def test_read_evaluations_does_not_read_send_results(client: AsyncClient) -> None:
    # 발송 결과는 발송 작업이 읽는다. 조회는 저장된 상태만 보여 준다
    _admin, headers = await _admin_headers(client)
    dispatch, (evaluation,) = await _given(EvaluationState.SENDING)
    schedule = await _given_schedule(
        dispatch, evaluation, EvaluationSendStatus.RESERVED, _TODAY - timedelta(days=1)
    )
    await UmsMsg.create(
        client_key=f"pw1-evs-test-{schedule.id}",
        traffic_type="normal",
        msg_status="complete",
        req_date=datetime.now(UTC),
        template_code="EVAL_SEND",
        done_code="10000",
    )
    await register_access_reason(client, headers, dispatch.checkup_result_id)

    listed = await client.get("/api/v1/evaluations", headers=headers)
    detail = await client.get(
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluations", headers=headers
    )

    assert (listed.status_code, detail.status_code) == (200, 200)
    assert detail.json()["data"]["items"][0]["activeScheduleId"] == schedule.id
    assert [row[2] for row in await _schedules(dispatch)] == [EvaluationSendStatus.RESERVED]
