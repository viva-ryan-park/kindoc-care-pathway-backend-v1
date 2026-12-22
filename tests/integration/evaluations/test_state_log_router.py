"""유소견 상태 이력 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from httpx import AsyncClient

from app.db.models import AccessLog, Account, CheckupResultDispatch, CheckupResultDispatchStateLog
from app.enums.accounts import AccountRole
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import DispatchStateType, EvaluationState
from app.lib.timezones import to_kst
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.logins import post_login


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluation/state-logs"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_log(
    dispatch: CheckupResultDispatch, state: EvaluationState, account: Account | None = None
) -> CheckupResultDispatchStateLog:
    return await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.EVALUATION, state=state, account=account
    )


async def test_list_state_logs_returns_evaluation_logs_newest_first(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch()
    # AI 처리는 시스템이라 바꾼 사람이 없다
    success = await _given_log(dispatch, EvaluationState.AI_SUCCESS)
    confirm = await _given_log(dispatch, EvaluationState.AI_CONFIRM, admin)
    # 다른 종류 이력과 다른 결과의 이력은 넣지 않는다
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.SUMMARY, state="SUMMARY_CONFIRM"
    )
    await _given_log(await create_checkup_result_dispatch(), EvaluationState.SENDING)

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "id": confirm.id,
            "evaluationState": "AI_CONFIRM",
            "changedAt": to_kst(confirm.created_at).isoformat(timespec="seconds"),
            "changer": {"id": admin.id, "name": admin.name},
        },
        {
            "id": success.id,
            "evaluationState": "AI_SUCCESS",
            "changedAt": to_kst(success.created_at).isoformat(timespec="seconds"),
            "changer": None,
        },
    ]
    # 수검자 개인정보가 없어 열람 기록을 남기지 않는다
    assert await AccessLog.all().count() == 0


async def test_list_state_logs_without_logs_returns_empty(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await client.get(_url(dispatch.checkup_result_id), headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_state_logs_group_scope_hides_changer_outside_accessible_centers(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    same_group = await create_checkup_center(group=group)
    other = await create_checkup_center()
    viewer = await create_account(account_role=AccountRole.USER, center_id=own.id)
    colleague = await create_account(account_role=AccountRole.USER, center_id=same_group.id)
    outsider = await create_account(account_role=AccountRole.USER, center_id=other.id)
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=own)
    )
    await _given_log(dispatch, EvaluationState.AI_CONFIRM, colleague)
    await _given_log(dispatch, EvaluationState.AI_CONFIRM, outsider)
    await _given_log(dispatch, EvaluationState.AI_CONFIRM, admin)

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, viewer)
    )

    changers = [log["changer"] for log in response.json()["data"]]
    assert changers == [None, None, {"id": colleague.id, "name": colleague.name}]


async def test_list_state_logs_center_scope_hides_same_group_changer(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER)
    same_group = await create_checkup_center(group=group)
    viewer = await create_account(account_role=AccountRole.USER, center_id=own.id)
    teammate = await create_account(account_role=AccountRole.USER, center_id=own.id)
    colleague = await create_account(account_role=AccountRole.USER, center_id=same_group.id)
    dispatch = await create_checkup_result_dispatch(
        checkup_result=await create_checkup_result(center=own)
    )
    await _given_log(dispatch, EvaluationState.AI_CONFIRM, teammate)
    await _given_log(dispatch, EvaluationState.AI_CONFIRM, colleague)

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, viewer)
    )

    changers = [log["changer"] for log in response.json()["data"]]
    assert changers == [None, {"id": teammate.id, "name": teammate.name}]


async def test_list_state_logs_other_center_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    dispatch = await create_checkup_result_dispatch()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, account)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"


async def test_list_state_logs_unknown_result_returns_404(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await client.get(_url(999999), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_list_state_logs_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_url(1))

    assert response.status_code == 401
