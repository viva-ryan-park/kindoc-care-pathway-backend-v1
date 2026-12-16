"""검사항목 관리 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_large_checkup, create_middle_checkup

_LARGE_URL = "/api/v1/large-checkups"


async def _login_headers(
    client: AsyncClient, *, account_role: AccountRole, center_id: int | None = None
) -> dict[str, str]:
    account = await create_account(account_role=account_role, center_id=center_id)
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def test_list_large_checkups_returns_tree_in_code_number_order(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    ca10 = await create_large_checkup(code="CA10", name="소변")
    ca2 = await create_large_checkup(code="CA2", name="혈액")
    ex12 = await create_middle_checkup(code="EX12", name="간", large_checkup=ca2)
    ex3 = await create_middle_checkup(code="EX3", name="지질", large_checkup=ca2)

    response = await client.get(_LARGE_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "id": ca2.id,
            "code": "CA2",
            "name": "혈액",
            "middleCheckups": [
                {"id": ex3.id, "code": "EX3", "name": "지질"},
                {"id": ex12.id, "code": "EX12", "name": "간"},
            ],
        },
        {"id": ca10.id, "code": "CA10", "name": "소변", "middleCheckups": []},
    ]


async def test_list_large_checkups_hospital_account_returns_403(client: AsyncClient) -> None:
    headers = await _login_headers(
        client, account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )

    response = await client.get(_LARGE_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


@pytest.mark.parametrize("url", [_LARGE_URL])
async def test_checkup_item_apis_no_token_returns_401(client: AsyncClient, url: str) -> None:
    response = await client.get(url)

    assert response.status_code == 401
