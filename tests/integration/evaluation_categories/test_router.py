"""유소견 카테고리 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.logins import post_login

_URL = "/api/v1/evaluation-categories"


async def _login_headers(client: AsyncClient, account_role: AccountRole) -> dict[str, str]:
    center_id = (await create_checkup_center()).id if account_role == AccountRole.USER else None
    account = await create_account(account_role=account_role, center_id=center_id)
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


@pytest.mark.parametrize("account_role", [AccountRole.ADMIN, AccountRole.USER])
async def test_returns_categories_in_display_order(
    client: AsyncClient, account_role: AccountRole
) -> None:
    for code, group, display_name, sort_order in [
        ("CH255", "유방 Mammo", "유방", 2),
        ("CH264", "유방 Mammo", "유방", 2),
        ("CH275", "CT", "CT", 1),
    ]:
        await create_small_checkup(
            code=code,
            is_evaluation_use=True,
            evaluation_group=group,
            evaluation_group_display_name=display_name,
            evaluation_group_sort_order=sort_order,
        )
    # 묶음 이름이 있어도 판정 항목이 아니면 카테고리가 아니다
    await create_small_checkup(code="CH310", evaluation_group="MRI/MRA")
    headers = await _login_headers(client, account_role)

    response = await client.get(_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"name": "CT", "displayName": "CT"},
        {"name": "유방 Mammo", "displayName": "유방"},
    ]


async def test_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_URL)

    assert response.status_code == 401
