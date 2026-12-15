"""계정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, datetime

from httpx import AsyncClient

from app.db.models import Account
from app.enums.accounts import AccountType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center

_ME_URL = "/api/v1/accounts/me"


async def _login(client: AsyncClient, email: str) -> str:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    access_token: str = response.json()["data"]["accessToken"]
    return access_token


def _bearer(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def test_get_my_account_valid_token_returns_my_account(client: AsyncClient) -> None:
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    account = await create_account(
        email="kim@kindoc.care", account_type=AccountType.USER, center_id=center.id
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
        "accountType": "USER",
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
    await create_account(email="admin@kindoc.care", account_type=AccountType.ADMIN)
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
