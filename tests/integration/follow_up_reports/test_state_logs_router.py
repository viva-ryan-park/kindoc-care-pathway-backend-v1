"""추적관찰 보고서 상태 이력 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    EvaluationState,
    SendState,
    SummaryState,
)
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.logins import post_login

_URL = "/api/v1/follow-up-reports"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_result(center: CheckupCenter) -> tuple[CheckupResult, CheckupResultDispatch]:
    checkup_result = await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        center=center,
        checkup_type=CheckupType.TOTAL,
        checkup_date=datetime(2026, 11, 30, 15, tzinfo=UTC),
    )
    dispatch = await CheckupResultDispatch.create(
        checkup_result=checkup_result, resv_type="WALK_IN", target_phone="01012345678"
    )
    return checkup_result, dispatch


async def _log(
    dispatch: CheckupResultDispatch,
    state_type: DispatchStateType,
    state: str,
    account: Account | None = None,
    send_date: date | None = None,
) -> CheckupResultDispatchStateLog:
    return await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=state_type, state=state, account=account, send_date=send_date
    )


async def _state_logs(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Any:
    return await client.get(f"{_URL}/{checkup_result_id}/state-logs", headers=headers)


async def test_list_state_logs_returns_send_states_newest_first(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    registered = await _log(dispatch, DispatchStateType.SUMMARY, SummaryState.REGISTERED, admin)
    ai = await _log(dispatch, DispatchStateType.SUMMARY, SummaryState.AI_SUMMARY_SUCCESS)
    confirm = await _log(dispatch, DispatchStateType.SUMMARY, SummaryState.SUMMARY_CONFIRM, admin)
    wait = await _log(
        dispatch, DispatchStateType.SEND, SendState.WAIT, admin, send_date=date(2026, 12, 20)
    )

    response = await _state_logs(client, await _headers(client, admin), checkup_result.id)

    assert response.status_code == 200, response.text
    items = response.json()["data"]
    assert [(item["id"], item["sendState"]) for item in items] == [
        (wait.id, "WAIT"),
        (confirm.id, "AVAILABLE"),
        (ai.id, "UNAVAILABLE"),
        (registered.id, "UNAVAILABLE"),
    ]
    assert items[0]["sendDate"] == "2026-12-20"
    assert items[1]["sendDate"] is None
    assert items[0]["changer"] == {"id": admin.id, "name": admin.name}
    assert items[2]["changer"] is None
    assert items[0]["changedAt"].endswith("+09:00")


async def test_list_state_logs_shows_every_row_after_send_result(client: AsyncClient) -> None:
    # 발송 결과 뒤의 종합소견 줄도 숨기지 않는다 (2026-12-18 결정, 기존과 다름)
    admin = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    for state_type, state in [
        (DispatchStateType.SEND, SendState.SUCCESS),
        (DispatchStateType.SEND, SendState.CANCEL),
        (DispatchStateType.SUMMARY, SummaryState.AI_SUMMARY_SUCCESS),
        (DispatchStateType.SUMMARY, SummaryState.SUMMARY_CONFIRM),
        (DispatchStateType.SEND, SendState.FAIL),
    ]:
        await _log(dispatch, state_type, state, admin)

    response = await _state_logs(client, await _headers(client, admin), checkup_result.id)

    assert [item["sendState"] for item in response.json()["data"]] == [
        "FAIL",
        "AVAILABLE",
        "UNAVAILABLE",
        "CANCEL",
        "SUCCESS",
    ]


async def test_list_state_logs_leaves_out_evaluation_logs(client: AsyncClient) -> None:
    # 유소견 이력은 추적관찰 이력에 넣지 않는다 (기존과 같음: 기존은 다른 테이블)
    admin = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    summary = await _log(dispatch, DispatchStateType.SUMMARY, SummaryState.AI_SUMMARY_PROCESSING)
    await _log(dispatch, DispatchStateType.EVALUATION, EvaluationState.AI_PROCESSING)
    send = await _log(dispatch, DispatchStateType.SEND, SendState.WAIT, admin)

    response = await _state_logs(client, await _headers(client, admin), checkup_result.id)

    assert [item["id"] for item in response.json()["data"]] == [send.id, summary.id]


async def test_list_state_logs_without_logs_returns_empty(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, _ = await _given_result(await create_checkup_center())

    response = await _state_logs(client, await _headers(client, admin), checkup_result.id)

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_state_logs_hospital_user_sees_only_same_group_hospital_changers(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    sibling = await create_checkup_center(group=group)
    other = await create_checkup_center()
    viewer = await create_account(account_role=AccountRole.USER, center_id=own.id)
    sibling_user = await create_account(account_role=AccountRole.USER, center_id=sibling.id)
    other_user = await create_account(account_role=AccountRole.USER, center_id=other.id)
    # 관리자는 센터가 있어도 가린다
    admin = await create_account(account_role=AccountRole.ADMIN, center_id=sibling.id)
    checkup_result, dispatch = await _given_result(sibling)
    await _log(dispatch, DispatchStateType.SUMMARY, SummaryState.REGISTERED, other_user)
    await _log(dispatch, DispatchStateType.SUMMARY, SummaryState.SUMMARY_CONFIRM, admin)
    await _log(dispatch, DispatchStateType.SEND, SendState.WAIT, sibling_user)
    await _log(dispatch, DispatchStateType.SEND, SendState.CANCEL, viewer)

    response = await _state_logs(client, await _headers(client, viewer), checkup_result.id)

    assert [item["changer"] for item in response.json()["data"]] == [
        {"id": viewer.id, "name": viewer.name},
        {"id": sibling_user.id, "name": sibling_user.name},
        None,
        None,
    ]


async def test_list_state_logs_admin_sees_every_changer(client: AsyncClient) -> None:
    center = await create_checkup_center()
    hospital_user = await create_account(account_role=AccountRole.USER, center_id=center.id)
    admin = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(center)
    await _log(dispatch, DispatchStateType.SEND, SendState.WAIT, hospital_user)

    response = await _state_logs(client, await _headers(client, admin), checkup_result.id)

    assert response.json()["data"][0]["changer"] == {
        "id": hospital_user.id,
        "name": hospital_user.name,
    }


async def test_list_state_logs_out_of_scope_returns_403(client: AsyncClient) -> None:
    viewer = await create_account(
        account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )
    checkup_result, _ = await _given_result(await create_checkup_center())

    response = await _state_logs(client, await _headers(client, viewer), checkup_result.id)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"


async def test_list_state_logs_missing_result_returns_404(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await _state_logs(client, await _headers(client, admin), 999_999)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_list_state_logs_records_no_access_log(client: AsyncClient) -> None:
    # 수검자 개인정보가 없어 열람 기록을 남기지 않는다 (2026-12-18 결정)
    admin = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, _ = await _given_result(await create_checkup_center())

    await _state_logs(client, await _headers(client, admin), checkup_result.id)

    assert not await AccessLog.exists()


async def test_list_state_logs_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(f"{_URL}/1/state-logs")

    assert response.status_code == 401
