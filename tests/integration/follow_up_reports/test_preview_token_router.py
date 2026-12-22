"""추적관찰 보고서 미리보기 토큰 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from typing import Any

import jwt
import pytest
from httpx import AsyncClient

from app.db.models import Account
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_results import create_checkup_result_dispatch
from tests.logins import post_login
from tests.rsa_test_keys import TEST_PREVIEW_PUBLIC_KEY


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/preview-token"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def _claims(token: str) -> dict[str, Any]:
    claims: dict[str, Any] = jwt.decode(token, TEST_PREVIEW_PUBLIC_KEY, algorithms=["RS256"])
    return claims


@pytest.mark.parametrize(
    ("role", "user_type"),
    [(AccountRole.ADMIN, "ADMIN"), (AccountRole.USER, "HOSPITAL")],
    ids=["admin", "hospital"],
)
async def test_preview_token_returns_token_for_caller_and_result_key(
    client: AsyncClient, role: AccountRole, user_type: str
) -> None:
    dispatch = await create_checkup_result_dispatch()
    checkup_result = await dispatch.checkup_result
    account = await create_account(
        account_role=role,
        center_id=None if role == AccountRole.ADMIN else checkup_result.center_id,
    )

    response = await client.post(_url(checkup_result.id), headers=await _headers(client, account))

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"token", "examineeId"}
    assert data["examineeId"] == checkup_result.result_key
    claims = _claims(data["token"])
    assert (claims["iss"], claims["sub"], claims["platform_id"], claims["user_type"]) == (
        "ADMIN",
        account.user_key,
        None,
        user_type,
    )
    assert claims["exp"] == pytest.approx(claims["iat"] + 10)


async def test_preview_token_other_center_returns_403(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    account = await create_account(
        account_role=AccountRole.USER, center_id=(await other.checkup_result).center_id
    )

    response = await client.post(
        _url(dispatch.checkup_result_id), headers=await _headers(client, account)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"


async def test_preview_token_unknown_result_returns_404(client: AsyncClient) -> None:
    account = await create_account(account_role=AccountRole.ADMIN)

    response = await client.post(_url(999999), headers=await _headers(client, account))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_preview_token_without_login_returns_401(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()

    response = await client.post(_url(dispatch.checkup_result_id))

    assert response.status_code == 401
