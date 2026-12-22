"""결과 입력용 검사항목 목록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.db.models import Account, SmallCheckup
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_middle_checkup, create_small_checkup
from tests.logins import post_login

_URL = "/api/v1/small-checkups/result-input"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _hospital_headers(client: AsyncClient) -> dict[str, str]:
    center = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    return await _headers(client, account)


async def test_list_result_input_checkups_groups_active_result_items_by_middle(
    client: AsyncClient,
) -> None:
    lipid = await create_middle_checkup(code="EX01", name="지질")
    urine = await create_middle_checkup(code="EX02", name="소변")
    empty = await create_middle_checkup(code="EX03", name="모두 제외")
    hdl = await create_small_checkup(code="CH131", name="HDL", middle_checkup=lipid, unit="mg/dL")
    await SmallCheckup.filter(id=hdl.id).update(sub_title="좋은 콜레스테롤")
    await create_small_checkup(code="CH201", name="요단백", middle_checkup=urine)
    await create_small_checkup(code="CH132", name="LDL", middle_checkup=lipid)
    await create_small_checkup(code="CH133", name="중지", middle_checkup=lipid, is_active=False)
    await create_small_checkup(
        code="CH134", name="입력 안 함", middle_checkup=lipid, is_result_use=False
    )
    await create_small_checkup(code="CH301", middle_checkup=empty, is_active=False)

    response = await client.get(_URL, headers=await _hospital_headers(client))

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "middleCheckupCode": "EX01",
            "middleCheckupName": "지질",
            "smallCheckups": [
                {"code": "CH131", "name": "HDL", "unit": "mg/dL", "subTitle": "좋은 콜레스테롤"},
                {"code": "CH132", "name": "LDL", "unit": "", "subTitle": ""},
            ],
        },
        {
            "middleCheckupCode": "EX02",
            "middleCheckupName": "소변",
            "smallCheckups": [{"code": "CH201", "name": "요단백", "unit": "", "subTitle": ""}],
        },
    ]


@pytest.mark.parametrize(
    "search",
    ["지질", "ex01", "hdl", "ch131", "콜레스테롤", "LDL"],
)
async def test_list_result_input_checkups_search_matches_middle_or_small_and_returns_all_smalls(
    client: AsyncClient, search: str
) -> None:
    lipid = await create_middle_checkup(code="EX01", name="지질")
    other = await create_middle_checkup(code="EX02", name="소변")
    hdl = await create_small_checkup(code="CH131", name="HDL", middle_checkup=lipid)
    await SmallCheckup.filter(id=hdl.id).update(sub_title="좋은 콜레스테롤")
    await create_small_checkup(code="CH132", name="LDL", middle_checkup=lipid)
    await create_small_checkup(code="CH201", name="요단백", middle_checkup=other)

    response = await client.get(
        _URL, params={"search": search}, headers=await _hospital_headers(client)
    )

    groups = response.json()["data"]
    assert [group["middleCheckupCode"] for group in groups] == ["EX01"]
    assert [small["code"] for small in groups[0]["smallCheckups"]] == ["CH131", "CH132"]


async def test_list_result_input_checkups_no_match_returns_empty(client: AsyncClient) -> None:
    await create_small_checkup(code="CH131", name="HDL")

    response = await client.get(
        _URL, params={"search": "없는말"}, headers=await _hospital_headers(client)
    )

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_result_input_checkups_snake_case_query_returns_400(
    client: AsyncClient,
) -> None:
    response = await client.get(
        _URL, params={"unknown_name": "1"}, headers=await _hospital_headers(client)
    )

    assert response.status_code == 400


async def test_list_result_input_checkups_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_URL)

    assert response.status_code == 401
