"""계정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from app.db.models import Account
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center

_ME_URL = "/api/v1/accounts/me"
_ACCOUNTS_URL = "/api/v1/accounts"


async def _login(client: AsyncClient, email: str) -> str:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    access_token: str = response.json()["data"]["accessToken"]
    return access_token


def _bearer(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def test_get_my_account_valid_token_returns_my_account(client: AsyncClient) -> None:
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    account = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    await create_account(email="lee@kindoc.care")
    access_token = await _login(client, "kim@kindoc.care")
    before = datetime.now(UTC).replace(microsecond=0)

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    data = response.json()["data"]
    last_visit_at = data.pop("lastVisitAt")
    assert data == {
        "id": account.id,
        "userKey": account.user_key,
        "email": "kim@kindoc.care",
        "name": "홍길동",
        "accountRole": "USER",
        "accessService": "PATHWAY",
        "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
        "isActive": True,
        "isAccountManager": False,
        "isPasswordChangeRequired": False,
    }
    # 이 요청의 접속 기록이 먼저 저장되므로 지금 시각이 나온다. 응답은 KST 다.
    assert last_visit_at.endswith("+09:00")
    assert datetime.fromisoformat(last_visit_at) >= before
    saved = await Account.get(id=account.id)
    assert saved.last_visit_at is not None
    assert datetime.fromisoformat(last_visit_at) == saved.last_visit_at.replace(microsecond=0)


async def test_get_my_account_admin_returns_null_center(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care", account_role=AccountRole.ADMIN)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["data"]["center"] is None


async def test_get_my_account_account_manager_returns_account_manager(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=True)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["data"]["isAccountManager"] is True


async def test_get_my_account_no_token_returns_401_unauthenticated(
    client: AsyncClient,
) -> None:
    response = await client.get(_ME_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_get_my_account_after_logout_returns_401_unauthenticated(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")
    access_token = await _login(client, "kim@kindoc.care")
    await client.post("/api/v1/auth/logout", headers=_bearer(access_token))

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_list_accounts_admin_returns_page(client: AsyncClient) -> None:
    admin = await create_account(email="admin@kindoc.care", is_account_manager=True)
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    user = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    data = response.json()["data"]
    # 관리자는 이 요청으로 로그인했으므로 마지막 접속 시각이 있다.
    admin_last_visit_at = data["items"][0].pop("lastVisitAt")
    assert admin_last_visit_at.endswith("+09:00")
    assert data == {
        "items": [
            {
                "id": admin.id,
                "userKey": admin.user_key,
                "accountRole": "ADMIN",
                "accessService": "PATHWAY",
                "center": None,
                "name": "홍길동",
                "email": "admin@kindoc.care",
                "isActive": True,
                "isAccountManager": True,
            },
            {
                "id": user.id,
                "userKey": user.user_key,
                "accountRole": "USER",
                "accessService": "PATHWAY",
                "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
                "name": "홍길동",
                "email": "kim@kindoc.care",
                "lastVisitAt": None,
                "isActive": True,
                "isAccountManager": False,
            },
        ],
        "pageData": {"page": 1, "pages": 1, "size": 50, "total": 2},
    }


async def test_list_accounts_camel_case_query_filters_and_pages(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care")
    gangnam = await create_checkup_center(name_kor="KMI 강남")
    busan = await create_checkup_center(name_kor="부산센터")
    target = await create_account(account_role=AccountRole.USER, center_id=gangnam.id)
    await create_account(account_role=AccountRole.USER, center_id=gangnam.id, is_active=False)
    await create_account(account_role=AccountRole.USER, center_id=busan.id)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(
        _ACCOUNTS_URL,
        params={
            "search": "강남",
            "centerId": gangnam.id,
            "accountRole": "USER",
            "accessService": "PATHWAY",
            "isActive": "true",
            "page": 1,
            "size": 10,
        },
        headers=_bearer(access_token),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["id"] for item in data["items"]] == [target.id]
    assert data["pageData"] == {"page": 1, "pages": 1, "size": 10, "total": 1}


@pytest.mark.parametrize(
    ("params", "location"),
    [
        ({"center_id": "1"}, ["query", "center_id"]),
        ({"accountRole": "MANAGER"}, ["query", "accountRole"]),
        ({"accessService": "CMS"}, ["query", "accessService"]),
        ({"size": "101"}, ["query", "size"]),
    ],
)
async def test_list_accounts_invalid_query_returns_400(
    client: AsyncClient, params: dict[str, str], location: list[str]
) -> None:
    await create_account(email="admin@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, params=params, headers=_bearer(access_token))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [location]


async def test_list_accounts_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "kim@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_list_accounts_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_ACCOUNTS_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_get_account_admin_returns_detail(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care")
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    user = await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=center.id,
        is_password_change_required=True,
    )
    await Account.filter(id=user.id).update(phone_number="010-1234-5678")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/{user.id}", headers=_bearer(access_token))

    assert response.status_code == 200
    data = response.json()["data"]
    created_at = data.pop("createdAt")
    updated_at = data.pop("updatedAt")
    assert data == {
        "id": user.id,
        "userKey": user.user_key,
        "accountRole": "USER",
        "accessService": "PATHWAY",
        "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
        "name": "홍길동",
        "email": "kim@kindoc.care",
        "phoneNumber": "010-1234-5678",
        "isActive": True,
        "isAccountManager": False,
        "isPasswordChangeRequired": True,
        "lastVisitAt": None,
        "lastVisitIpAddress": None,
        "lastVisitUserAgent": None,
    }
    # 응답 시각은 KST 다.
    saved = await Account.get(id=user.id)
    assert created_at.endswith("+09:00")
    assert datetime.fromisoformat(created_at) == saved.created_at.replace(microsecond=0)
    assert datetime.fromisoformat(updated_at) == saved.updated_at.replace(microsecond=0)


async def test_get_account_admin_after_login_returns_last_visit(client: AsyncClient) -> None:
    admin = await create_account(email="admin@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(
        f"{_ACCOUNTS_URL}/{admin.id}",
        headers=_bearer(access_token)
        | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["lastVisitAt"] is not None
    assert (data["lastVisitIpAddress"], data["lastVisitUserAgent"]) == ("198.51.100.9", "Chrome/1")


async def test_get_account_unknown_id_returns_404(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/999999", headers=_bearer(access_token))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_get_account_non_number_id_returns_400_with_camel_case_location(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/abc", headers=_bearer(access_token))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["path", "accountId"]]


async def test_get_account_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    user = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "kim@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/{user.id}", headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_get_account_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(f"{_ACCOUNTS_URL}/1")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
