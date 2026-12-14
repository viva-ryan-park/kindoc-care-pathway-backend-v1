"""미사용 계정 차단 통합 테스트 (보안 점검표 AC-05).

로그인·토큰 갱신은 막히고 로그인 뒤 일반 요청은 막히지 않는지 본다. 기간은 설정 기본값 90일이다.
"""

from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie

from httpx import AsyncClient, Response

from app.auth.router import REFRESH_COOKIE_NAME
from app.db.models import Account, AuditLog, LoginFailure
from app.enums.audit_logs import AuditAction, AuditReason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.login_locks import create_login_failures

_LOGIN_URL = "/api/v1/auth/login"
_REFRESH_URL = "/api/v1/auth/refresh"
_EMAIL = "kim@kindoc.care"
_WRONG_PASSWORD = "Wrong1234!"  # pragma: allowlist secret (테스트 전용 값)


async def _set_moments(
    account: Account,
    *,
    days_ago: int,
    released_days_ago: int | None = None,
) -> None:
    """마지막 접속·만든 시각을 days_ago 일 전으로, 차단을 푼 시각을 released_days_ago 일 전으로."""
    now = datetime.now(UTC)
    await Account.filter(id=account.id).update(
        last_visit_at=now - timedelta(days=days_ago),
        created_at=now - timedelta(days=days_ago),
        inactivity_released_at=None
        if released_days_ago is None
        else now - timedelta(days=released_days_ago),
    )


async def _login(
    client: AsyncClient, password: str = PASSWORD, *, is_force: bool = False
) -> Response:
    return await client.post(
        _LOGIN_URL, json={"email": _EMAIL, "password": password, "is_force": is_force}
    )


async def _refresh(client: AsyncClient, refresh_token: str) -> Response:
    return await client.post(
        _REFRESH_URL, headers={"Cookie": f"{REFRESH_COOKIE_NAME}={refresh_token}"}
    )


async def test_login_inactive_account_returns_403_and_saves_rejected_log(
    client: AsyncClient,
) -> None:
    account = await create_account(email=_EMAIL)
    await _set_moments(account, days_ago=91)

    response = await _login(client)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"
    assert "set-cookie" not in response.headers
    assert (await Account.get(id=account.id)).refresh_token_hash == ""
    [log] = await AuditLog.filter(action=AuditAction.LOGIN_REJECTED)
    assert (log.target_id, log.reason, log.login_email) == (
        str(account.id),
        AuditReason.ACCOUNT_INACTIVE,
        _EMAIL,
    )


async def test_login_recent_visit_succeeds(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)
    await _set_moments(account, days_ago=89)

    response = await _login(client)

    assert response.status_code == 200


async def test_login_never_visited_counts_from_created_at(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)
    long_ago = datetime.now(UTC) - timedelta(days=91)
    await Account.filter(id=account.id).update(last_visit_at=None, created_at=long_ago)

    response = await _login(client)

    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"


async def test_login_released_recently_succeeds(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)
    await _set_moments(account, days_ago=200, released_days_ago=1)

    response = await _login(client)

    assert response.status_code == 200


async def test_login_inactive_wrong_password_returns_401_and_counts_failure(
    client: AsyncClient,
) -> None:
    account = await create_account(email=_EMAIL)
    await _set_moments(account, days_ago=91)

    response = await _login(client, _WRONG_PASSWORD)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "LOGIN_FAILED"
    assert await LoginFailure.filter(email=_EMAIL).count() == 1


async def test_login_inactive_right_password_clears_failures(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)
    await _set_moments(account, days_ago=91)
    await create_login_failures(3)

    await _login(client)

    assert await LoginFailure.filter(email=_EMAIL).count() == 0


async def test_login_stopped_and_inactive_returns_account_stopped(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL, is_active=False)
    await _set_moments(account, days_ago=91)

    response = await _login(client)

    assert response.json()["error"]["code"] == "ACCOUNT_STOPPED"


async def test_login_inactive_with_active_session_returns_inactive(client: AsyncClient) -> None:
    # 다른 곳에 로그인되어 있어도 중복 로그인보다 미사용을 먼저 알린다.
    account = await create_account(
        email=_EMAIL,
        refresh_token_hash="a" * 64,
        refresh_token_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    await _set_moments(account, days_ago=91)

    response = await _login(client)

    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"


async def test_refresh_inactive_account_returns_403_and_clears_cookie(
    client: AsyncClient,
) -> None:
    account = await create_account(email=_EMAIL)
    login = await _login(client)
    refresh_token = SimpleCookie(login.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    await _set_moments(account, days_ago=91)

    response = await _refresh(client, refresh_token)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"
    assert SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value == ""
    [log] = await AuditLog.filter(action=AuditAction.REFRESH_FAILED)
    assert (log.target_id, log.reason) == (str(account.id), AuditReason.ACCOUNT_INACTIVE)


async def test_authenticated_request_inactive_account_is_not_blocked(
    client: AsyncClient,
) -> None:
    # 로그인 뒤 요청은 미사용으로 막지 않고, 요청하면 마지막 접속 시각이 바뀐다.
    account = await create_account(email=_EMAIL)
    login = await _login(client)
    access_token = login.json()["data"]["access_token"]
    await _set_moments(account, days_ago=91)

    response = await client.get(
        "/api/v1/accounts/me", headers={"Authorization": f"Bearer {access_token}"}
    )

    assert response.status_code == 200
    saved = await Account.get(id=account.id)
    assert saved.last_visit_at is not None
    assert datetime.now(UTC) - saved.last_visit_at < timedelta(minutes=1)
