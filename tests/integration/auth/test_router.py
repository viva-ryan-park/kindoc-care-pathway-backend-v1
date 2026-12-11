"""로그인 API 통합 테스트 — HTTP 요청부터 DB 저장까지."""

from http.cookies import SimpleCookie

from httpx import AsyncClient

from app.auth.router import REFRESH_COOKIE_NAME
from app.db.models import Account
from app.lib.tokens import hash_token
from tests.factories.accounts import PASSWORD, create_account

_LOGIN_URL = "/api/v1/auth/login"


async def test_login_valid_credentials_returns_access_token_and_account(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {
        "access_token",
        "access_token_expires_at",
        "refresh_token_expires_at",
        "name",
        "account_type",
    }
    assert (data["name"], data["account_type"]) == ("홍길동", "ADMIN")
    assert data["access_token_expires_at"].endswith("+09:00")


async def test_login_valid_credentials_sets_refresh_token_cookie(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    cookie = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME]
    assert cookie.value
    assert cookie["path"] == "/api/v1/auth"
    assert cookie["max-age"] == "3600"
    assert cookie["httponly"] is True
    assert cookie["secure"] is True
    assert cookie["samesite"].lower() == "strict"


async def test_login_valid_credentials_saves_refresh_token_hash_and_client(
    client: AsyncClient,
) -> None:
    account = await create_account(email="kim@kindoc.care")

    response = await client.post(
        _LOGIN_URL,
        json={"email": "kim@kindoc.care", "password": PASSWORD},
        headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.7", "User-Agent": "Mozilla/5.0"},
    )

    refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    saved = await Account.get(id=account.id)
    assert saved.refresh_token_hash == hash_token(refresh_token)
    assert saved.last_visit_at is not None
    assert (saved.last_visit_ip_address, saved.last_visit_user_agent) == (
        "203.0.113.7",
        "Mozilla/5.0",
    )


async def test_login_wrong_password_returns_401_login_failed(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")

    response = await client.post(
        _LOGIN_URL,
        json={"email": "kim@kindoc.care", "password": "wrong-password"},  # pragma: allowlist secret
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "LOGIN_FAILED"
    assert "set-cookie" not in response.headers
    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.last_visit_at) == ("", None)


async def test_login_unknown_email_returns_401_login_failed(client: AsyncClient) -> None:
    response = await client.post(
        _LOGIN_URL, json={"email": "nobody@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "LOGIN_FAILED"


async def test_login_stopped_account_returns_403_account_stopped(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care", is_active=False)

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_STOPPED"


async def test_login_invalid_email_returns_400_validation_error(client: AsyncClient) -> None:
    response = await client.post(_LOGIN_URL, json={"email": "not-an-email", "password": PASSWORD})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
