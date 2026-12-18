"""AI 콜백 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import SummaryKind, SummaryState
from tests.conftest import TEST_AI_CALLBACK_API_KEY
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_results import create_checkup_result_dispatch

_KEY_HEADERS = {"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY}


def _url(result_key: str, kind: str) -> str:
    return f"/api/v1/result/dispatch/{result_key}/callback/{kind}"


async def _requested(summary_state: SummaryState = SummaryState.AI_SUMMARY_PROCESSING) -> str:
    """AI 소견을 요청한 검진 결과의 키."""
    dispatch = await create_checkup_result_dispatch()
    dispatch.summary_state = summary_state
    await dispatch.save()
    return (await dispatch.checkup_result).result_key


async def _dispatch(result_key: str) -> CheckupResultDispatch:
    return await CheckupResultDispatch.get(checkup_result__result_key=result_key)


async def _state_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch_id).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    account: Account = await create_account(account_role=AccountRole.ADMIN)
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


@pytest.mark.parametrize(
    ("kind", "summary_kind"),
    [("primary", SummaryKind.AI_PRIMARY), ("secondary", SummaryKind.AI_SECONDARY)],
)
async def test_summary_callback_adds_summary_and_returns_200(
    client: AsyncClient, kind: str, summary_kind: SummaryKind
) -> None:
    result_key = await _requested()

    response = await client.put(
        _url(result_key, kind), json={"summary": "이상 소견 없음"}, headers=_KEY_HEADERS
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "resultKey": result_key,
        "summaryState": "AI_SUMMARY_SUCCESS",
    }
    dispatch = await _dispatch(result_key)
    assert dispatch.summary_state == SummaryState.AI_SUMMARY_SUCCESS
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [(item.summary, item.status, item.account_id) for item in summaries] == [
        ("이상 소견 없음", summary_kind, None)
    ]
    assert await _state_logs(dispatch.id) == [("AI_SUMMARY_SUCCESS", None)]


async def test_summary_callback_after_fail_returns_200(client: AsyncClient) -> None:
    result_key = await _requested(SummaryState.AI_SUMMARY_FAIL)

    response = await client.put(
        _url(result_key, "primary"), json={"summary": "소견"}, headers=_KEY_HEADERS
    )

    assert response.json()["data"]["summaryState"] == "AI_SUMMARY_SUCCESS"


async def test_summary_callback_blank_summary_sets_fail(client: AsyncClient) -> None:
    result_key = await _requested()

    response = await client.put(
        _url(result_key, "primary"), json={"summary": "  "}, headers=_KEY_HEADERS
    )

    assert response.json()["data"]["summaryState"] == "AI_SUMMARY_FAIL"
    dispatch = await _dispatch(result_key)
    assert not await CheckupResultSummary.filter(dispatch_id=dispatch.id).exists()


async def test_failure_callback_with_any_body_sets_fail(client: AsyncClient) -> None:
    result_key = await _requested()

    response = await client.put(
        _url(result_key, "failure"), content=b"anything", headers=_KEY_HEADERS
    )

    assert response.status_code == 200
    assert response.json()["data"] == {"resultKey": result_key, "summaryState": "AI_SUMMARY_FAIL"}
    dispatch = await _dispatch(result_key)
    assert dispatch.summary_state == SummaryState.AI_SUMMARY_FAIL
    assert await _state_logs(dispatch.id) == [("AI_SUMMARY_FAIL", None)]


@pytest.mark.parametrize(
    "summary_state",
    [SummaryState.REGISTERED, SummaryState.AI_SUMMARY_SUCCESS, SummaryState.SUMMARY_CONFIRM],
)
async def test_summary_callback_not_requested_returns_409(
    client: AsyncClient, summary_state: SummaryState
) -> None:
    result_key = await _requested(summary_state)

    response = await client.put(
        _url(result_key, "primary"), json={"summary": "소견"}, headers=_KEY_HEADERS
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AI_SUMMARY_NOT_REQUESTED"
    assert response.json()["error"]["details"] == [{"summaryState": summary_state}]
    dispatch = await _dispatch(result_key)
    assert dispatch.summary_state == summary_state
    assert not await CheckupResultSummary.filter(dispatch_id=dispatch.id).exists()


@pytest.mark.parametrize("kind", ["primary", "secondary", "failure"])
async def test_callback_unknown_key_returns_404(client: AsyncClient, kind: str) -> None:
    response = await client.put(
        _url("no-such-key", kind), json={"summary": "소견"}, headers=_KEY_HEADERS
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_summary_callback_unknown_field_returns_400(client: AsyncClient) -> None:
    result_key = await _requested()

    response = await client.put(
        _url(result_key, "primary"),
        json={"summary": "소견", "other": 1},
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 400


@pytest.mark.parametrize("kind", ["primary", "secondary", "failure"])
@pytest.mark.parametrize(
    "headers",
    [{}, {"x-adoc-api-key": "wrong-key"}, {"x-adoc-api-key": ""}],
    ids=["no-key", "wrong-key", "empty-key"],
)
async def test_callback_without_right_key_returns_401_and_changes_nothing(
    client: AsyncClient, kind: str, headers: dict[str, str]
) -> None:
    result_key = await _requested()

    response = await client.put(_url(result_key, kind), json={"summary": "소견"}, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AI_CALLBACK_UNAUTHORIZED"
    assert (await _dispatch(result_key)).summary_state == SummaryState.AI_SUMMARY_PROCESSING


async def test_callback_with_admin_token_returns_401(client: AsyncClient) -> None:
    # 관리자 토큰으로는 콜백을 부를 수 없다 (2026-12-18 결정)
    result_key = await _requested()
    headers = await _admin_headers(client)

    response = await client.put(
        _url(result_key, "primary"), json={"summary": "소견"}, headers=headers
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AI_CALLBACK_UNAUTHORIZED"
    assert (await _dispatch(result_key)).summary_state == SummaryState.AI_SUMMARY_PROCESSING


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", "/api/v1/checkup-results"),
        ("GET", "/api/v1/accounts"),
        ("POST", "/api/v1/checkup-results"),
    ],
)
async def test_callback_key_on_other_api_returns_401(
    client: AsyncClient, method: str, url: str
) -> None:
    # 콜백 키로는 콜백 밖의 API 를 부를 수 없다 (2026-12-18 결정)
    response = await client.request(method, url, headers=_KEY_HEADERS)

    assert response.status_code == 401
