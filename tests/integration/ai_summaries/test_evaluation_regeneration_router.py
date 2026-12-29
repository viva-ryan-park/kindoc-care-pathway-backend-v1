"""유소견 재판정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationState,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from tests.conftest import TEST_AI_CALLBACK_API_KEY
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation_send_schedule,
)
from tests.integration.conftest import FakeInnerpink
from tests.logins import post_login

_REGENERATE_PATH = "/finding-classification/regenerate"
_OLD_TRANSACTION_ID = "enq_20261220_0123456789abcdef0123456789abcdef"


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluation/regeneration"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given(
    evaluation_state: EvaluationState, *, center_code: str | None = None
) -> CheckupResultDispatch:
    center = await create_checkup_center(code=center_code) if center_code else None
    checkup_result = await create_checkup_result(center=center) if center else None
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=evaluation_state,
        evaluation_transaction_id=_OLD_TRANSACTION_ID,
    )
    return await CheckupResultDispatch.get(id=dispatch.id).select_related("checkup_result")


async def _evaluation_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


@pytest.mark.parametrize(
    "evaluation_state",
    [
        EvaluationState.REGISTERED,
        EvaluationState.AI_PROCESSING,
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_FAILURE,
    ],
)
async def test_regenerate_evaluation_sends_request_and_returns_200(
    client: AsyncClient, innerpink: FakeInnerpink, evaluation_state: EvaluationState
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(evaluation_state)

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": dispatch.checkup_result_id,
        "evaluationState": "AI_PROCESSING",
    }
    [request] = innerpink.requests
    assert (request.method, request.url.path) == ("PUT", _REGENERATE_PATH)
    assert request.url.params["examinee_id"] == dispatch.checkup_result.result_key
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == EvaluationState.AI_PROCESSING
    # 새 유소견 요청 번호. 이전 요청의 콜백은 버린다
    assert saved.evaluation_transaction_id == request.url.params["transaction_id"]
    assert saved.evaluation_transaction_id.startswith("rgn_")
    assert saved.evaluation_edited_at is not None
    # 유소견 쪽 수정이라 등록(수정)일시는 그대로다
    assert saved.last_edited_at == dispatch.last_edited_at
    # 누른 관리자가 변경자다
    assert await _evaluation_logs(dispatch.id) == [("AI_PROCESSING", admin.id)]


@pytest.mark.parametrize(
    "evaluation_state",
    [EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT],
)
async def test_regenerate_evaluation_after_confirm_returns_409(
    client: AsyncClient, innerpink: FakeInnerpink, evaluation_state: EvaluationState
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(evaluation_state)

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AI_EVALUATION_REGENERATE_NOT_ALLOWED"
    assert response.json()["error"]["details"] == [{"evaluationState": evaluation_state.value}]
    assert innerpink.requests == []
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == evaluation_state
    assert await _evaluation_logs(dispatch.id) == []


@pytest.mark.parametrize(
    ("status_code", "body"),
    [(500, None), (404, None), (200, {"success": False})],
)
async def test_regenerate_evaluation_ai_server_failure_returns_502_and_restores_state(
    client: AsyncClient,
    innerpink: FakeInnerpink,
    status_code: int,
    body: dict[str, bool] | None,
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(EvaluationState.AI_FAILURE)
    innerpink.status_codes[_REGENERATE_PATH] = status_code
    innerpink.bodies[_REGENERATE_PATH] = body

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AI_EVALUATION_REQUEST_FAILED"
    assert response.json()["error"]["details"] == [{"checkupResultId": dispatch.checkup_result_id}]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == EvaluationState.AI_FAILURE
    assert saved.evaluation_edited_at is None
    # 분류중으로 바꿨다가 되돌린 이력이 남는다
    assert await _evaluation_logs(dispatch.id) == [
        ("AI_PROCESSING", admin.id),
        ("AI_FAILURE", admin.id),
    ]


async def test_regenerate_evaluation_unknown_result_returns_404(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await client.post(_url(999999), headers=await _headers(client, admin))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert innerpink.requests == []


async def test_regenerate_evaluation_hospital_user_out_of_scope_returns_403(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    own = await create_checkup_center(code="H00007")
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    dispatch = await _given(EvaluationState.AI_SUCCESS, center_code="H00008")

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, account)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert innerpink.requests == []


async def test_regenerate_evaluation_hospital_user_own_center_returns_200(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    own = await create_checkup_center(code="H00007")
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result = await create_checkup_result(center=own)
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)

    response = await client.post(_url(checkup_result.id), headers=await _headers(client, account))

    assert response.status_code == 200
    assert await _evaluation_logs(dispatch.id) == [("AI_PROCESSING", account.id)]


@pytest.mark.parametrize(
    "headers",
    [{}, {"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY}],
    ids=["no-token", "callback-key"],
)
async def test_regenerate_evaluation_without_login_returns_401(
    client: AsyncClient, innerpink: FakeInnerpink, headers: dict[str, str]
) -> None:
    # AI 서버 콜백 키로는 재판정을 부를 수 없다
    dispatch = await _given(EvaluationState.AI_SUCCESS)

    response = await client.post(_url(dispatch.checkup_result_id), headers=headers)

    assert response.status_code == 401
    assert innerpink.requests == []


async def test_regenerate_evaluation_then_old_callback_is_discarded(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    # 재판정 뒤에 오는 이전 요청의 콜백은 저장하지 않는다
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(EvaluationState.AI_SUCCESS)
    await client.post(_url(dispatch.checkup_result_id), headers=await _headers(client, admin))

    response = await client.post(
        "/api/v1/result/evaluation/callback/failure",
        json={
            "result_key": dispatch.checkup_result.result_key,
            "transaction_id": _OLD_TRANSACTION_ID,
        },
        headers={"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY},
    )

    assert response.status_code == 201
    assert response.json()["state"] == 2
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == EvaluationState.AI_PROCESSING


async def test_regenerate_evaluation_with_confirmed_item_returns_409(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(EvaluationState.AI_SUCCESS)
    await CheckupResultEvaluationState.create(
        dispatch=dispatch,
        small_checkup=await create_small_checkup(),
        review_status=EvaluationReviewStatus.CONFIRMED,
    )

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AI_EVALUATION_REGENERATE_NOT_ALLOWED"
    assert innerpink.requests == []


async def test_regenerate_evaluation_cancels_reservations_by_account(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(EvaluationState.AI_FAILURE)
    small_checkup = await create_small_checkup()
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    await CheckupResultEvaluationState.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        review_status=EvaluationReviewStatus.CONFIRMED,
        send_status=EvaluationItemSendStatus.SCHEDULED,
        send_date=schedule.send_date,
    )

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    await schedule.refresh_from_db()
    assert schedule.status == EvaluationSendStatus.CANCEL
    [event] = await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id)
    assert (event.event_type, event.account_id, event.detail) == (
        EvaluationEventType.CANCELED,
        admin.id,
        {"send_date": "2026-12-24", "reason": "RECLASSIFY"},
    )
