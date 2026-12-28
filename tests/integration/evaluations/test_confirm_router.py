"""유소견 판정 수정·검토 확정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient

from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
)
from app.lib.timezones import to_kst
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.logins import post_login


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluation"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_dispatch(
    state: EvaluationState = EvaluationState.AI_SUCCESS,
) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_state=state)
    return dispatch


async def _given_evaluation(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None = EvaluationLevel.HIGH,
) -> CheckupResultEvaluation:
    return await CheckupResultEvaluation.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        level=level,
        origin_value="160",
        ai_ref_value="100 미만",
        ai_ref_unit="mg/dL",
    )


async def _given_schedule(
    dispatch: CheckupResultDispatch, small_checkup: SmallCheckup, status: EvaluationSendStatus
) -> None:
    await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch, small_checkup=small_checkup, send_date=date(2026, 12, 24), status=status
    )


async def _confirm(
    client: AsyncClient, account: Account, dispatch: CheckupResultDispatch, *edits: dict[str, str]
) -> Any:
    return await client.post(
        _url(dispatch.checkup_result_id),
        headers=await _headers(client, account),
        json={"editValues": list(edits)},
    )


async def _states(dispatch: CheckupResultDispatch) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch.id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def test_confirm_evaluation_updates_levels_and_confirms(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch()
    hdl = await create_small_checkup(code="CH10")
    ldl = await create_small_checkup(code="CH11")
    hdl_evaluation = await _given_evaluation(dispatch, hdl, EvaluationLevel.HIGH)
    ldl_evaluation = await _given_evaluation(dispatch, ldl, EvaluationLevel.MEDIUM)

    response = await _confirm(client, admin, dispatch, {"smallCheckupCode": "CH10", "level": "LOW"})

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # 보낸 항목만 고치고, 결과 값·참고치는 그대로다
    assert [(item["id"], item["level"], item["originValue"]) for item in data["items"]] == [
        (hdl_evaluation.id, "LOW", "160"),
        (ldl_evaluation.id, "MEDIUM", "160"),
    ]
    assert data["evaluationState"] == "AI_CONFIRM"
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.evaluation_state, saved.account_id) == (EvaluationState.AI_CONFIRM, admin.id)
    assert saved.evaluation_edited_at is not None
    assert await _states(dispatch) == [("AI_CONFIRM", admin.id)]
    last_log = await CheckupResultDispatchStateLog.get(dispatch_id=dispatch.id)
    assert data["stateLastEditedAt"] == to_kst(last_log.created_at).isoformat(timespec="seconds")


async def test_confirm_evaluation_again_logs_every_confirm(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch(EvaluationState.AI_CONFIRM)
    await _given_evaluation(dispatch, await create_small_checkup())

    headers = await _headers(client, admin)

    first = await client.post(
        _url(dispatch.checkup_result_id), headers=headers, json={"editValues": []}
    )
    second = await client.post(
        _url(dispatch.checkup_result_id), headers=headers, json={"editValues": []}
    )

    assert (first.status_code, second.status_code) == (200, 200)
    assert await _states(dispatch) == [("AI_CONFIRM", admin.id), ("AI_CONFIRM", admin.id)]


async def test_confirm_evaluation_turns_off_changed_after_confirm(client: AsyncClient) -> None:
    # 사람이 다시 확인한 결과만 끈다. 다른 결과의 표시는 그대로다
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch(EvaluationState.AI_CONFIRM)
    other = await _given_dispatch(EvaluationState.AI_CONFIRM)
    await CheckupResultDispatch.all().update(is_changed_after_confirm=True)
    await _given_evaluation(dispatch, await create_small_checkup())

    response = await _confirm(client, admin, dispatch)

    assert response.json()["data"]["isChangedAfterConfirm"] is False
    await dispatch.refresh_from_db()
    await other.refresh_from_db()
    assert (dispatch.is_changed_after_confirm, other.is_changed_after_confirm) == (False, True)


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        # 한 항목이라도 미지정이면 발송 중이다
        ((EvaluationSendStatus.SUCCESS, None), "SENDING"),
        ((EvaluationSendStatus.SUCCESS, EvaluationSendStatus.CANCEL), "SENDING"),
        ((EvaluationSendStatus.SUCCESS, EvaluationSendStatus.SUCCESS), "ALL_SENT"),
    ],
)
async def test_confirm_evaluation_with_schedules_restores_send_state(
    client: AsyncClient,
    statuses: tuple[EvaluationSendStatus | None, ...],
    expected: str,
) -> None:
    user = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch(EvaluationState.SENDING)
    for status in statuses:
        small_checkup = await create_small_checkup()
        await _given_evaluation(dispatch, small_checkup)
        if status is not None:
            await _given_schedule(dispatch, small_checkup, status)

    response = await _confirm(client, user, dispatch)

    assert response.json()["data"]["evaluationState"] == expected
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == expected
    # 확정 줄 뒤에 다시 정한 상태 줄을 남긴다
    assert await _states(dispatch) == [("AI_CONFIRM", user.id), (expected, user.id)]


async def test_confirm_evaluation_leaves_out_unjudged_items(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch()
    judged = await create_small_checkup()
    await _given_evaluation(dispatch, judged)
    unjudged = await create_small_checkup(code="CH12")
    await _given_evaluation(dispatch, unjudged, None)
    # 판정하지 못한 항목에 예약 줄이 있을 수 없지만, 있어도 상태 계산에 넣지 않는다
    await _given_schedule(dispatch, judged, EvaluationSendStatus.SUCCESS)

    response = await _confirm(
        client, admin, dispatch, {"smallCheckupCode": "CH12", "level": "HIGH"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "EVALUATION_ITEM_NOT_FOUND"
    assert response.json()["error"]["details"] == [{"smallCheckupCode": "CH12"}]
    assert (await CheckupResultEvaluation.get(small_checkup_id=unjudged.id)).level is None


async def test_confirm_evaluation_unknown_code_changes_nothing(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch()
    await _given_evaluation(dispatch, await create_small_checkup(code="CH10"))

    response = await _confirm(
        client,
        admin,
        dispatch,
        {"smallCheckupCode": "CH10", "level": "LOW"},
        {"smallCheckupCode": "CH99", "level": "LOW"},
    )

    assert response.status_code == 400
    assert (await CheckupResultEvaluation.get(dispatch_id=dispatch.id)).level == "HIGH"
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.evaluation_state, saved.account_id) == (EvaluationState.AI_SUCCESS, None)
    assert await _states(dispatch) == []


@pytest.mark.parametrize(
    "state",
    [EvaluationState.REGISTERED, EvaluationState.AI_PROCESSING, EvaluationState.AI_FAILURE],
)
async def test_confirm_evaluation_before_ai_success_returns_409(
    client: AsyncClient, state: EvaluationState
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch(state)

    response = await _confirm(client, admin, dispatch)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EVALUATION_NOT_CONFIRMABLE"
    assert response.json()["error"]["details"] == [{"evaluationState": state.value}]
    assert await _states(dispatch) == []


async def test_confirm_evaluation_hospital_user_own_center(client: AsyncClient) -> None:
    own = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=own.id)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=own)
    )
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=EvaluationState.AI_SUCCESS
    )

    response = await _confirm(client, user, dispatch)

    assert response.status_code == 200
    assert await _states(dispatch) == [("AI_CONFIRM", user.id)]


async def test_confirm_evaluation_other_center_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=own.id)
    dispatch = await _given_dispatch()

    response = await _confirm(client, user, dispatch)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await _states(dispatch) == []


async def test_confirm_evaluation_unknown_result_returns_404(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await client.post(
        _url(999999), headers=await _headers(client, admin), json={"editValues": []}
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_confirm_evaluation_invalid_body_returns_400(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given_dispatch()
    headers = await _headers(client, admin)

    missing = await client.post(_url(dispatch.checkup_result_id), headers=headers, json={})
    bad_level = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"editValues": [{"smallCheckupCode": "CH10", "level": "3"}]},
    )

    assert (missing.status_code, bad_level.status_code) == (400, 400)
    assert await _states(dispatch) == []


async def test_confirm_evaluation_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(_url(1), json={"editValues": []})

    assert response.status_code == 401
