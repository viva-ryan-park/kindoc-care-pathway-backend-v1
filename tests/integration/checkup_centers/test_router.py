"""센터 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.enums.accounts import AccountType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import (
    create_center_group,
    create_checkup_center,
    create_hospital_category,
)

_CENTERS_URL = "/api/v1/checkup-centers"
_GROUPS_URL = "/api/v1/center-groups"


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    account = await create_account(account_type=AccountType.ADMIN)
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def test_list_checkup_centers_returns_page(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원", code="HC2")
    center = await create_checkup_center(
        code="H00007",
        name_kor="KMI 강남",
        hospital_category=category,
        group=await create_center_group(group_name="KMI"),
    )
    await create_checkup_center(name_kor="부산센터")

    response = await client.get(
        _CENTERS_URL, params={"search": "강남", "category": "HC2"}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "items": [
            {
                "id": center.id,
                "name": "KMI 강남",
                "code": "H00007",
                "category": "종합병원",
                "tel": "0212345678",
                "address": "서울 강남구 테헤란로 123, 5층",
                "groupName": "KMI",
                "isOperation": True,
            }
        ],
        "pageData": {"page": 1, "pages": 1, "size": 20, "total": 1},
    }


async def test_list_checkup_centers_camel_case_query_filters_and_pages(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    group = await create_center_group(group_name="KMI")
    expected = await create_checkup_center(group=group, is_operation=False)
    await create_checkup_center(group=group, is_operation=True)
    await create_checkup_center(is_operation=False)

    response = await client.get(
        _CENTERS_URL,
        params={"isOperation": "false", "groupId": group.id, "page": 1, "size": 1},
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["id"] for item in data["items"]] == [expected.id]
    assert data["pageData"] == {"page": 1, "pages": 1, "size": 1, "total": 1}


@pytest.mark.parametrize("name", ["is_operation", "group_id", "unknown"])
async def test_list_checkup_centers_unknown_query_name_returns_400(
    client: AsyncClient, name: str
) -> None:
    headers = await _admin_headers(client)

    response = await client.get(_CENTERS_URL, params={name: "1"}, headers=headers)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["query", name]]


async def test_list_checkup_centers_unknown_category_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.get(_CENTERS_URL, params={"category": "HC99"}, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HOSPITAL_CATEGORY_NOT_FOUND"


async def test_get_checkup_center_returns_detail(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남", is_operation=False)

    response = await client.get(f"{_CENTERS_URL}/{center.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": center.id,
        "name": "KMI 강남",
        "code": "H00007",
        "category": "종합병원",
        "tel": "0212345678",
        "address": "서울 강남구 테헤란로 123, 5층",
        "isGroup": False,
        "groupName": "",
        "isOperation": False,
    }


async def test_get_checkup_center_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/999999", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_NOT_FOUND"


async def test_get_checkup_center_non_number_id_returns_400_with_camel_case_location(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/abc", headers=headers)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["path", "centerId"]]


async def test_check_center_code_new_code_returns_200(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00001")

    response = await client.get(f"{_CENTERS_URL}/codes/H00002", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] is None


async def test_check_center_code_existing_code_returns_409(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00001")

    response = await client.get(f"{_CENTERS_URL}/codes/H00001", headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CENTER_CODE_DUPLICATED"


@pytest.mark.parametrize("code", ["12345", "h12345", "H", "H12a45", "H" + "1" * 30])
async def test_check_center_code_wrong_format_returns_400(client: AsyncClient, code: str) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/codes/{code}", headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_check_center_code_max_length_returns_200(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/codes/H{'1' * 29}", headers=headers)

    assert response.status_code == 200


async def test_list_center_groups_returns_all(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    first = await create_center_group(group_name="하나로")
    second = await create_center_group(group_name="KMI")

    response = await client.get(_GROUPS_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": first.id, "name": "하나로"},
        {"id": second.id, "name": "KMI"},
    ]


@pytest.mark.parametrize(
    "url",
    [_CENTERS_URL, f"{_CENTERS_URL}/1", f"{_CENTERS_URL}/codes/H00001", _GROUPS_URL],
)
async def test_center_apis_hospital_account_returns_403(client: AsyncClient, url: str) -> None:
    account = await create_account(
        account_type=AccountType.USER, center_id=(await create_checkup_center()).id
    )
    login = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    response = await client.get(url, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


@pytest.mark.parametrize(
    "url",
    [_CENTERS_URL, f"{_CENTERS_URL}/1", f"{_CENTERS_URL}/codes/H00001", _GROUPS_URL],
)
async def test_center_apis_no_token_returns_401(client: AsyncClient, url: str) -> None:
    response = await client.get(url)

    assert response.status_code == 401
