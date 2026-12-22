"""종합소견 재생성 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.db.models import Account, CheckupResultDispatch, CheckupResultDispatchStateLog
from app.enums.accounts import AccountRole
from app.enums.checkup_results import SummaryState
from app.lib.timezones import to_kst
from tests.conftest import TEST_AI_CALLBACK_API_KEY
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.integration.conftest import FakeInnerpink
from tests.logins import post_login

_LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/summary/regeneration"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given(
    summary_state: SummaryState,
    *,
    ai_requested_at: datetime | None = None,
    created_at: datetime | None = None,
) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        summary_state=summary_state,
        ai_requested_at=ai_requested_at,
        created_at=created_at or dispatch.created_at,
    )
    return await CheckupResultDispatch.get(id=dispatch.id).select_related("checkup_result")


async def _state_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch_id).order_by("id")
    return [(log.state, log.account_id) for log in logs]


@pytest.mark.parametrize(
    ("summary_state", "ai_requested_at"),
    [
        (SummaryState.AI_SUMMARY_SUCCESS, None),
        (SummaryState.AI_SUMMARY_FAIL, None),
        (SummaryState.AI_SUMMARY_PROCESSING, _LONG_AGO),
    ],
)
async def test_regenerate_summary_sends_change_state_and_returns_200(
    client: AsyncClient,
    innerpink: FakeInnerpink,
    summary_state: SummaryState,
    ai_requested_at: datetime | None,
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(summary_state, ai_requested_at=ai_requested_at)

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": dispatch.checkup_result_id,
        "summaryState": "AI_SUMMARY_PROCESSING",
    }
    [request] = innerpink.requests
    assert request.url.path == "/queue/change-state"
    assert request.url.params["examinee_id"] == dispatch.checkup_result.result_key
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.AI_SUMMARY_PROCESSING
    assert saved.transaction_id == request.url.params["transaction_id"]
    assert saved.transaction_id.startswith("chg_")
    assert saved.ai_requested_at is not None
    assert saved.ai_requested_at > _LONG_AGO
    # 누른 관리자가 변경자다
    assert await _state_logs(dispatch.id) == [("AI_SUMMARY_PROCESSING", admin.id)]


async def test_regenerate_summary_not_in_ai_server_enqueues(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(SummaryState.AI_SUMMARY_FAIL)
    innerpink.status_codes["/queue/change-state"] = 404

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    assert innerpink.paths() == ["/queue/change-state", "/queue/enqueue"]
    assert innerpink.body()["examinee_id"] == dispatch.checkup_result.result_key
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.transaction_id == innerpink.body()["transaction_id"]


async def test_regenerate_summary_registered_after_wait_enqueues(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(SummaryState.REGISTERED, created_at=_LONG_AGO)

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    assert innerpink.paths() == ["/queue/enqueue"]
    assert innerpink.body()["transaction_id"].startswith("enq_")


@pytest.mark.parametrize(
    ("summary_state", "field"),
    [
        (SummaryState.AI_SUMMARY_PROCESSING, "ai_requested_at"),
        (SummaryState.REGISTERED, "created_at"),
    ],
)
async def test_regenerate_summary_within_wait_returns_409_with_retry_time(
    client: AsyncClient, innerpink: FakeInnerpink, summary_state: SummaryState, field: str
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    since = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=3)
    dispatch = await _given(summary_state, **{field: since})

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AI_SUMMARY_REGENERATE_NOT_ALLOWED"
    assert response.json()["error"]["details"] == [
        {
            "summaryState": summary_state,
            "retryAvailableAt": to_kst(since + timedelta(minutes=10)).isoformat(),
        }
    ]
    assert innerpink.requests == []
    assert await _state_logs(dispatch.id) == []


async def test_regenerate_summary_confirmed_returns_409(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(SummaryState.SUMMARY_CONFIRM)

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 409
    assert response.json()["error"]["details"] == [{"summaryState": "SUMMARY_CONFIRM"}]
    assert innerpink.requests == []


async def test_regenerate_summary_ai_server_failure_returns_502_and_keeps_state(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _given(SummaryState.AI_SUMMARY_SUCCESS)
    innerpink.status_codes["/queue/change-state"] = 500

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, admin)
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AI_SUMMARY_REQUEST_FAILED"
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    # 이미 있는 AI 소견이 실패로 보이지 않게 그대로 둔다 (2026-12-18 결정)
    assert saved.summary_state == SummaryState.AI_SUMMARY_SUCCESS
    assert saved.transaction_id is None
    assert await _state_logs(dispatch.id) == []


async def test_regenerate_summary_unknown_result_returns_404(client: AsyncClient) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await client.post(_url(999), headers=await _headers(client, admin))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_regenerate_summary_hospital_user_out_of_scope_returns_403(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    own = await create_checkup_center(code="H00007")
    other = await create_checkup_center(code="H00008")
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result = await create_checkup_result(center=other)
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        summary_state=SummaryState.AI_SUMMARY_SUCCESS
    )

    response = await client.post(_url(checkup_result.id), headers=await _headers(client, account))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert innerpink.requests == []


async def test_regenerate_summary_hospital_user_own_center_returns_200(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    own = await create_checkup_center(code="H00007")
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result = await create_checkup_result(center=own)
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        summary_state=SummaryState.AI_SUMMARY_FAIL
    )

    response = await client.post(_url(checkup_result.id), headers=await _headers(client, account))

    assert response.status_code == 200
    assert await _state_logs(dispatch.id) == [("AI_SUMMARY_PROCESSING", account.id)]


@pytest.mark.parametrize(
    "headers",
    [{}, {"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY}],
    ids=["no-token", "callback-key"],
)
async def test_regenerate_summary_without_login_returns_401(
    client: AsyncClient, innerpink: FakeInnerpink, headers: dict[str, str]
) -> None:
    # AI 서버 콜백 키로는 재생성을 부를 수 없다
    dispatch = await _given(SummaryState.AI_SUMMARY_SUCCESS)

    response = await client.post(_url(dispatch.checkup_result_id), headers=headers)

    assert response.status_code == 401
    assert innerpink.requests == []
