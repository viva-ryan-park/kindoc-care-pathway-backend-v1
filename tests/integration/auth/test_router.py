"""로그인 API 통합 테스트 — HTTP 요청부터 DB 저장까지."""

from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie

from httpx import AsyncClient, Response

from app.auth.router import REFRESH_COOKIE_NAME
from app.db.models import Account, AuditLog
from app.lib.tokens import hash_token
from tests.factories.accounts import PASSWORD, create_account

_LOGIN_URL = "/api/v1/auth/login"
_REFRESH_URL = "/api/v1/auth/refresh"
_LOGOUT_URL = "/api/v1/auth/logout"
_REFRESH_COOKIE_URL = "/api/v1/auth/refresh-cookie"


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
        "accessToken",
        "accessTokenExpiresAt",
        "refreshTokenExpiresAt",
        "name",
        "accountRole",
        "isPasswordChangeRequired",
        "isTotpSetupRequired",
    }
    assert (data["name"], data["accountRole"]) == ("홍길동", "ADMIN")
    assert data["isPasswordChangeRequired"] is False
    # 2차 인증을 등록한 관리자다.
    assert data["isTotpSetupRequired"] is False
    assert data["accessTokenExpiresAt"].endswith("+09:00")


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


async def test_login_active_session_without_force_returns_409_duplicate_session(
    client: AsyncClient,
) -> None:
    expires_at = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=30)
    account = await create_account(
        email="kim@kindoc.care", refresh_token_hash="a" * 64, refresh_token_expires_at=expires_at
    )

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_SESSION"
    assert "set-cookie" not in response.headers
    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("a" * 64, expires_at)


async def test_login_active_session_with_force_replaces_refresh_token(client: AsyncClient) -> None:
    account = await create_account(
        email="kim@kindoc.care",
        refresh_token_hash="a" * 64,
        refresh_token_expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD, "isForce": True}
    )

    assert response.status_code == 200
    refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    saved = await Account.get(id=account.id)
    assert saved.refresh_token_hash == hash_token(refresh_token)


async def test_login_expired_session_logs_in_without_force(client: AsyncClient) -> None:
    await create_account(
        email="kim@kindoc.care",
        refresh_token_hash="a" * 64,
        refresh_token_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 200


async def test_login_twice_without_force_returns_409_duplicate_session(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")
    body = {"email": "kim@kindoc.care", "password": PASSWORD}
    await client.post(_LOGIN_URL, json=body)

    response = await client.post(_LOGIN_URL, json=body)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_SESSION"


async def _login(client: AsyncClient) -> str:
    """로그인하고 받은 리프레시 토큰 쿠키 값을 돌려준다."""
    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )
    return SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value


async def _refresh(client: AsyncClient, refresh_token: str | None) -> Response:
    headers = {"Cookie": f"{REFRESH_COOKIE_NAME}={refresh_token}"} if refresh_token else {}
    return await client.post(_REFRESH_URL, headers=headers)


def _assert_refresh_cookie_cleared(response: Response) -> None:
    cookie = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME]
    assert cookie.value == ""
    # 넣을 때와 이름·경로·속성이 같아야 브라우저가 지운다.
    assert (cookie["max-age"], cookie["path"]) == ("0", "/api/v1/auth")
    assert (cookie["httponly"], cookie["secure"]) == (True, True)
    assert cookie["samesite"].lower() == "strict"


async def test_refresh_valid_cookie_returns_new_tokens_and_cookie(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    current = await _login(client)
    logged_in = await Account.get(id=account.id)

    response = await _refresh(client, current)

    assert response.status_code == 200
    assert set(response.json()["data"]) == {
        "accessToken",
        "accessTokenExpiresAt",
        "refreshTokenExpiresAt",
    }
    cookie = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME]
    assert cookie.value != current
    assert (cookie["path"], cookie["max-age"], cookie["httponly"]) == (
        "/api/v1/auth",
        "10800",
        True,
    )
    saved = await Account.get(id=account.id)
    assert saved.refresh_token_hash == hash_token(cookie.value)
    # 갱신은 마지막 접속 정보를 바꾸지 않는다.
    assert saved.last_visit_at == logged_in.last_visit_at


async def test_refresh_used_cookie_again_returns_401_session_replaced(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    current = await _login(client)
    await _refresh(client, current)

    response = await _refresh(client, current)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_REPLACED"
    # 다른 탭이 먼저 갱신했다면 브라우저에 새 쿠키가 있으므로 지우지 않는다.
    assert "set-cookie" not in response.headers


async def test_refresh_no_cookie_returns_401_session_expired(client: AsyncClient) -> None:
    response = await _refresh(client, None)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_EXPIRED"
    _assert_refresh_cookie_cleared(response)


async def test_refresh_wrong_cookie_returns_401_invalid_token(client: AsyncClient) -> None:
    response = await _refresh(client, "not-a-jwt")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"
    _assert_refresh_cookie_cleared(response)


async def test_refresh_after_logout_returns_401_session_expired(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    current = await _login(client)
    # 로그아웃하면 저장된 해시가 빈다.
    await Account.filter(id=account.id).update(refresh_token_hash="", refresh_token_expires_at=None)

    response = await _refresh(client, current)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_EXPIRED"
    _assert_refresh_cookie_cleared(response)


async def test_refresh_stopped_account_returns_403_account_stopped(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    current = await _login(client)
    await Account.filter(id=account.id).update(is_active=False)

    response = await _refresh(client, current)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_STOPPED"
    assert (await Account.get(id=account.id)).refresh_token_hash == hash_token(current)
    _assert_refresh_cookie_cleared(response)


async def test_login_stopped_account_does_not_touch_cookie(client: AsyncClient) -> None:
    # 로그인의 사용 중지는 쿠키를 지우는 오류가 아니다. 갱신에서만 지운다.
    await create_account(email="kim@kindoc.care", is_active=False)

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_STOPPED"
    assert "set-cookie" not in response.headers


async def _login_with_access_token(client: AsyncClient) -> tuple[str, str]:
    """로그인하고 액세스 토큰과 리프레시 토큰 쿠키 값을 돌려준다."""
    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )
    refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    return response.json()["data"]["accessToken"], refresh_token


async def _logout(client: AsyncClient, access_token: str | None) -> Response:
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    return await client.post(_LOGOUT_URL, headers=headers)


async def test_logout_valid_token_clears_refresh_token_and_cookie(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    access_token, _ = await _login_with_access_token(client)

    response = await _logout(client, access_token)

    assert response.status_code == 200
    assert response.json()["data"] is None
    cookie = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME]
    assert cookie.value == ""
    assert (cookie["max-age"], cookie["path"]) == ("0", "/api/v1/auth")
    assert (cookie["httponly"], cookie["secure"]) == (True, True)
    assert cookie["samesite"].lower() == "strict"
    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.refresh_token_expires_at) == ("", None)


async def test_logout_then_same_tokens_are_rejected(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    access_token, refresh_token = await _login_with_access_token(client)
    await _logout(client, access_token)

    access_response = await _logout(client, access_token)
    refresh_response = await _refresh(client, refresh_token)

    assert access_response.status_code == 401
    assert access_response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert refresh_response.status_code == 401
    assert refresh_response.json()["error"]["code"] == "SESSION_EXPIRED"


async def test_logout_then_login_without_force_succeeds(client: AsyncClient) -> None:
    # 로그아웃하면 로그인된 곳이 없으므로 중복 로그인으로 막히지 않는다.
    await create_account(email="kim@kindoc.care")
    access_token, _ = await _login_with_access_token(client)
    await _logout(client, access_token)

    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD}
    )

    assert response.status_code == 200


async def test_logout_no_token_returns_401_unauthenticated(client: AsyncClient) -> None:
    response = await _logout(client, None)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert "set-cookie" not in response.headers


async def test_delete_refresh_cookie_without_token_returns_204_and_clears_cookie(
    client: AsyncClient,
) -> None:
    response = await client.delete(_REFRESH_COOKIE_URL)

    assert response.status_code == 204
    assert response.content == b""
    _assert_refresh_cookie_cleared(response)


async def test_delete_refresh_cookie_keeps_session_and_saves_no_log(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    current = await _login(client)
    log_count = await AuditLog.all().count()

    response = await client.delete(
        _REFRESH_COOKIE_URL, headers={"Cookie": f"{REFRESH_COOKIE_NAME}={current}"}
    )

    assert response.status_code == 204
    # 이 브라우저의 쿠키만 지운다. 세션(저장된 리프레시 토큰)과 감사 기록은 그대로다.
    saved = await Account.get(id=account.id)
    assert saved.refresh_token_hash == hash_token(current)
    assert await AuditLog.all().count() == log_count


_RESTORE_URL = "/api/v1/auth/restore"


async def _restore(client: AsyncClient, refresh_token: str | None) -> Response:
    headers = {"Cookie": f"{REFRESH_COOKIE_NAME}={refresh_token}"} if refresh_token else {}
    return await client.post(_RESTORE_URL, headers=headers)


async def test_restore_valid_cookie_returns_access_token_without_extending(
    client: AsyncClient,
) -> None:
    account = await create_account(email="kim@kindoc.care")
    login = await client.post(_LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD})
    current = SimpleCookie(login.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    logged_in = await Account.get(id=account.id)

    response = await _restore(client, current)

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"accessToken", "accessTokenExpiresAt", "refreshTokenExpiresAt"}
    # 끝나는 시각은 로그인 때 그대로다.
    assert data["refreshTokenExpiresAt"] == login.json()["data"]["refreshTokenExpiresAt"]
    assert data["accessTokenExpiresAt"] == data["refreshTokenExpiresAt"]
    # 리프레시 토큰 쿠키는 그대로 둔다.
    assert "set-cookie" not in response.headers
    saved = await Account.get(id=account.id)
    assert saved.refresh_token_hash == hash_token(current)
    assert saved.refresh_token_expires_at == logged_in.refresh_token_expires_at
    assert saved.last_visit_at == logged_in.last_visit_at
    # 새 액세스 토큰으로 로그아웃할 수 있다 = 로그인 API 를 부를 수 있다.
    assert (await _logout(client, data["accessToken"])).status_code == 200


async def test_restore_then_refresh_still_works(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    current = await _login(client)
    await _restore(client, current)

    response = await _refresh(client, current)

    assert response.status_code == 200


async def test_restore_after_refresh_with_old_cookie_returns_401_session_replaced(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")
    current = await _login(client)
    await _refresh(client, current)

    response = await _restore(client, current)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_REPLACED"
    assert "set-cookie" not in response.headers


async def test_restore_no_cookie_returns_401_session_expired_and_clears_cookie(
    client: AsyncClient,
) -> None:
    response = await _restore(client, None)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_EXPIRED"
    _assert_refresh_cookie_cleared(response)


async def test_restore_after_logout_returns_401_session_expired(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    access_token, current = await _login_with_access_token(client)
    await _logout(client, access_token)

    response = await _restore(client, current)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_EXPIRED"
    _assert_refresh_cookie_cleared(response)


async def test_restore_stopped_account_returns_403_and_records_failure(
    client: AsyncClient,
) -> None:
    account = await create_account(email="kim@kindoc.care")
    current = await _login(client)
    await Account.filter(id=account.id).update(is_active=False)

    response = await _restore(client, current)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_STOPPED"
    _assert_refresh_cookie_cleared(response)
    log = await AuditLog.filter(action="REFRESH_FAILED").get()
    assert (log.reason, log.target_id) == ("ACCOUNT_STOPPED", str(account.id))
