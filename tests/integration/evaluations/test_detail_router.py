"""유소견 판정 조회 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from typing import Any

from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
)
from app.lib.timezones import to_kst
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
)
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_dispatch,
)
from tests.logins import post_login


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluations"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return await _headers(client, await create_account(account_role=AccountRole.ADMIN))


async def _given_evaluation(
    dispatch: CheckupResultDispatch, small_checkup: SmallCheckup, level: EvaluationLevel | None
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
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    status: EvaluationSendStatus,
    send_date: date = date(2026, 12, 24),
) -> CheckupResultEvaluationSendSchedule:
    return await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch, small_checkup=small_checkup, send_date=send_date, status=status
    )


async def _get(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Any:
    await register_access_reason(client, headers, checkup_result_id)
    response = await client.get(_url(checkup_result_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_get_evaluations_returns_items_state_and_last_change(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=EvaluationState.SENDING
    )
    middle = await create_middle_checkup(
        code="EX1", name="지질", large_checkup=await create_large_checkup(code="CA1", name="혈액")
    )
    hdl = await create_small_checkup(code="CH10", name="HDL 콜레스테롤", middle_checkup=middle)
    ldl = await create_small_checkup(code="CH11", name="LDL 콜레스테롤", middle_checkup=middle)
    unjudged = await create_small_checkup(code="CH12", middle_checkup=middle)
    hdl_evaluation = await _given_evaluation(dispatch, hdl, EvaluationLevel.HIGH)
    ldl_evaluation = await _given_evaluation(dispatch, ldl, EvaluationLevel.MEDIUM)
    # AI 가 판정하지 못한 항목은 넣지 않는다
    await _given_evaluation(dispatch, unjudged, None)
    # HDL: 24일 예약을 취소하고 26일로 다시 예약 → 가장 나중 줄이 발송 정보
    await _given_schedule(dispatch, hdl, EvaluationSendStatus.CANCEL)
    latest = await _given_schedule(dispatch, hdl, EvaluationSendStatus.RESERVED, date(2026, 12, 26))
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch,
        state_type=DispatchStateType.EVALUATION,
        state=EvaluationState.AI_CONFIRM,
    )
    last_log = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.EVALUATION, state=EvaluationState.SENDING
    )
    # 다른 종류 이력은 보지 않는다
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.SEND, state="WAIT"
    )

    data = await _get(client, await _admin_headers(client), dispatch.checkup_result_id)

    common = {
        "middleCheckupCode": "EX1",
        "middleCheckupName": "지질",
        "largeCheckupCode": "CA1",
        "largeCheckupName": "혈액",
        "originValue": "160",
        "aiRefValue": "100 미만",
        "aiRefUnit": "mg/dL",
    }
    assert data == {
        "items": [
            {
                **common,
                "id": hdl_evaluation.id,
                "smallCheckupCode": "CH10",
                "smallCheckupName": "HDL 콜레스테롤",
                "level": "HIGH",
                "sendInfo": {
                    "state": "RESERVED",
                    "sendDate": "2026-12-26",
                    "stateChangedAt": to_kst(latest.updated_at).isoformat(timespec="seconds"),
                },
            },
            {
                **common,
                "id": ldl_evaluation.id,
                "smallCheckupCode": "CH11",
                "smallCheckupName": "LDL 콜레스테롤",
                "level": "MEDIUM",
                "sendInfo": None,
            },
        ],
        "evaluationState": "SENDING",
        "isChangedAfterConfirm": False,
        "stateLastEditedAt": to_kst(last_log.created_at).isoformat(timespec="seconds"),
    }


async def test_get_evaluations_without_evaluations_returns_empty(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()

    data = await _get(client, await _admin_headers(client), dispatch.checkup_result_id)

    assert data == {
        "items": [],
        "evaluationState": "REGISTERED",
        "isChangedAfterConfirm": False,
        "stateLastEditedAt": None,
    }


async def test_get_evaluations_shows_changed_after_confirm(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(is_changed_after_confirm=True)

    data = await _get(client, await _admin_headers(client), dispatch.checkup_result_id)

    assert data["isChangedAfterConfirm"] is True


async def test_get_evaluations_records_view_access_log(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    account = await create_account(account_role=AccountRole.ADMIN)
    headers = {**await _headers(client, account), "User-Agent": "Chrome/1"}

    await _get(client, headers, dispatch.checkup_result_id)

    saved = await AccessLog.get()
    assert (saved.account_id, saved.action, saved.checkup_result_id, saved.user_agent) == (
        account.id,
        AccessAction.VIEW,
        dispatch.checkup_result_id,
        "Chrome/1",
    )


async def test_get_evaluations_hospital_user_sees_own_center(client: AsyncClient) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=own)
    )
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    data = await _get(client, await _headers(client, account), dispatch.checkup_result_id)

    assert data["evaluationState"] == "REGISTERED"


async def test_get_evaluations_other_center_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    dispatch = await create_checkup_result_dispatch()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, account)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await AccessLog.all().count() == 0


async def test_get_evaluations_unknown_result_returns_404(client: AsyncClient) -> None:
    response = await client.get(_url(999999), headers=await _admin_headers(client))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert await AccessLog.all().count() == 0


async def test_get_evaluations_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_url(1))

    assert response.status_code == 401


async def test_get_evaluations_keeps_state_changed_at_of_finished_row(
    client: AsyncClient,
) -> None:
    dispatch = await create_checkup_result_dispatch()
    small_checkup = await create_small_checkup()
    await _given_evaluation(dispatch, small_checkup, EvaluationLevel.HIGH)
    schedule = await _given_schedule(dispatch, small_checkup, EvaluationSendStatus.SUCCESS)
    sent_at = datetime(2026, 12, 24, 5, 1, tzinfo=UTC)
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(updated_at=sent_at)

    data = await _get(client, await _admin_headers(client), dispatch.checkup_result_id)

    assert data["items"][0]["sendInfo"] == {
        "state": "SUCCESS",
        "sendDate": "2026-12-24",
        "stateChangedAt": "2026-12-24T14:01:00+09:00",
    }
