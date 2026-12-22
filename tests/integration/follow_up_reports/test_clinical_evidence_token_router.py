"""임상근거 보고서 토큰 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from typing import Any

import jwt
import pytest
from httpx import AsyncClient

from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.logins import post_login
from tests.rsa_test_keys import TEST_PREVIEW_PUBLIC_KEY

_URL = "/api/v1/clinical-evidence-reports/token"


@pytest.mark.parametrize(
    ("role", "user_type"),
    [(AccountRole.ADMIN, "ADMIN"), (AccountRole.USER, "HOSPITAL")],
    ids=["admin", "hospital"],
)
async def test_clinical_evidence_token_returns_token_for_caller(
    client: AsyncClient, role: AccountRole, user_type: str
) -> None:
    center = None if role == AccountRole.ADMIN else await create_checkup_center()
    account = await create_account(
        account_role=role, center_id=None if center is None else center.id
    )
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    response = await client.post(_URL, headers=headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"token"}
    # 미리보기 토큰과 같은 내용이다
    claims: dict[str, Any] = jwt.decode(
        data["token"], TEST_PREVIEW_PUBLIC_KEY, algorithms=["RS256"]
    )
    assert (claims["iss"], claims["sub"], claims["platform_id"], claims["user_type"]) == (
        "ADMIN",
        account.user_key,
        None,
        user_type,
    )
    assert claims["exp"] == pytest.approx(claims["iat"] + 10)


async def test_clinical_evidence_token_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(_URL)

    assert response.status_code == 401
