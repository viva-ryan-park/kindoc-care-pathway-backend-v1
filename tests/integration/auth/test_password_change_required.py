"""비밀번호를 바꿔야 하는 계정 통합 테스트 — 로그인은 되고, 열어 둔 API 만 쓸 수 있는지 본다.

막히는 쪽(get_current_account, get_current_admin)은 test_dependencies.py 에서 본다.
"""

from http.cookies import SimpleCookie

from httpx import AsyncClient

from app.auth.router import REFRESH_COOKIE_NAME
from tests.factories.accounts import PASSWORD, create_account

_LOGIN_URL = "/api/v1/auth/login"
_ME_URL = "/api/v1/accounts/me"
_NEW_PASSWORD = "Second2@pass"  # pragma: allowlist secret (테스트 전용 값)


async def _login(client: AsyncClient) -> tuple[str, str]:
    """로그인하고 액세스 토큰과 리프레시 토큰 쿠키 값을 돌려준다."""
    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )
    refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    return response.json()["data"]["access_token"], refresh_token


def _bearer(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def test_login_change_required_succeeds_with_change_required(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care", is_password_change_required=True)

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 200
    assert response.json()["data"]["is_password_change_required"] is True


async def test_me_change_required_returns_change_required(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care", is_password_change_required=True)
    access_token, _ = await _login(client)

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["data"]["is_password_change_required"] is True


async def test_logout_change_required_succeeds(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care", is_password_change_required=True)
    access_token, _ = await _login(client)

    response = await client.post("/api/v1/auth/logout", headers=_bearer(access_token))

    assert response.status_code == 200


async def test_refresh_change_required_succeeds(client: AsyncClient) -> None:
    # 바꾸는 동안 액세스 토큰이 끝나도 갱신해서 이어 갈 수 있다.
    await create_account(email="kim@kindoc.care", is_password_change_required=True)
    _, refresh_token = await _login(client)

    response = await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE_NAME}={refresh_token}"}
    )

    assert response.status_code == 200


async def test_change_password_change_required_then_me_shows_not_required(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care", is_password_change_required=True)
    access_token, _ = await _login(client)

    response = await client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": _NEW_PASSWORD},
        headers=_bearer(access_token),
    )

    assert response.status_code == 200
    new_access_token = response.json()["data"]["access_token"]
    me = await client.get(_ME_URL, headers=_bearer(new_access_token))
    assert me.json()["data"]["is_password_change_required"] is False
