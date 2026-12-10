"""로그인 API 통합 테스트 — 실제 MySQL(testcontainers)에 HTTP 로 호출한다 (TER-005)."""

import asyncio
import itertools
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response

from app.db.models import (
    Account,
    AuditLog,
    AuthSession,
    LoginFailure,
    LoginLock,
    PasswordHistory,
)
from app.enums.accounts import AccountStatus, AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.enums.auth_sessions import SessionRevokeReason
from tests.factories.accounts import PASSWORD, WEAK_PASSWORD, create_account

_LOGIN_URL = "/api/v1/auth/login"
_REFRESH_URL = "/api/v1/auth/refresh"
_LOGOUT_URL = "/api/v1/auth/logout"
_EXTEND_URL = "/api/v1/auth/extend"
_ME_URL = "/api/v1/me"
_TOTP_SETUP_URL = "/api/v1/auth/totp/setup"
_TOTP_CONFIRM_URL = "/api/v1/auth/totp/confirm"
_PASSWORD_URL = "/api/v1/auth/password"
_NEW_PASSWORD = "NewPassword2@"  # pragma: allowlist secret (테스트 전용 값)
_COOKIE = "pathway_refresh_token"


def _data(body: dict[str, Any]) -> Any:
    assert body["success"] is True
    assert body["error"] is None
    return body["data"]


def _error_code(response: Response) -> str:
    body = response.json()
    assert body["success"] is False
    code: str = body["error"]["code"]
    return code


async def _login(client: AsyncClient, email: str) -> Response:
    return await client.post(_LOGIN_URL, json={"email": email, "password": PASSWORD})


def _deletes_refresh_cookie(response: Response) -> bool:
    """응답이 리프레시 토큰 쿠키를 지우는지 (빈 값, Max-Age=0, 로그인 API 경로)."""
    header = response.headers.get("set-cookie", "")
    return (
        header.startswith(f'{_COOKIE}=""')
        and "Max-Age=0" in header
        and "Path=/api/v1/auth" in header
    )


def _bearer(response: Response) -> dict[str, str]:
    return {"Authorization": f"Bearer {_data(response.json())['access_token']}"}


async def test_login_valid_credentials_returns_token_and_http_only_cookie(
    client: AsyncClient,
) -> None:
    account = await create_account(email="user@example.com")

    response = await _login(client, " User@Example.com ")

    assert response.status_code == 200
    data = _data(response.json())
    assert data["token_type"] == "Bearer"
    assert data["access_token_expires_at"].endswith("+09:00")
    assert "refresh_token" not in data
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/api/v1/auth" in cookie
    saved = await Account.get(id=account.id)
    assert saved.last_login_at is not None
    session = await AuthSession.get(account_id=account.id)
    # 쿠키 값이 아니라 해시만 저장한다
    assert client.cookies[_COOKIE] != session.refresh_token_hash


async def test_login_wrong_password_and_missing_account_return_same_error(
    client: AsyncClient,
) -> None:
    await create_account(email="user@example.com")

    wrong_password = await client.post(
        _LOGIN_URL, json={"email": "user@example.com", "password": WEAK_PASSWORD}
    )
    missing_account = await _login(client, "missing@example.com")

    assert wrong_password.status_code == missing_account.status_code == 401
    assert _error_code(wrong_password) == _error_code(missing_account) == "LOGIN_FAILED"
    assert wrong_password.json()["error"]["message"] == missing_account.json()["error"]["message"]
    assert await AuthSession.all().count() == 0


async def test_login_stopped_account_returns_403(client: AsyncClient) -> None:
    await create_account(email="user@example.com", status=AccountStatus.STOPPED)

    response = await _login(client, "user@example.com")

    assert response.status_code == 403
    assert _error_code(response) == "ACCOUNT_STOPPED"


async def test_me_with_access_token_returns_my_account(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    login = await _login(client, "user@example.com")

    response = await client.get(_ME_URL, headers=_bearer(login))

    assert response.status_code == 200
    data = _data(response.json())
    assert data["id"] == account.id
    assert data["email"] == "user@example.com"
    assert "password_hash" not in data


async def test_me_without_or_with_bad_token_returns_401(client: AsyncClient) -> None:
    without_token = await client.get(_ME_URL)
    bad_token = await client.get(_ME_URL, headers={"Authorization": "Bearer not-a-jwt"})

    assert without_token.status_code == bad_token.status_code == 401
    assert _error_code(without_token) == _error_code(bad_token) == "UNAUTHENTICATED"


async def test_refresh_with_cookie_rotates_cookie_and_keeps_session_expiry(
    client: AsyncClient,
) -> None:
    await create_account(email="user@example.com")
    login = await _login(client, "user@example.com")
    old_cookie = client.cookies[_COOKIE]

    response = await client.post(_REFRESH_URL)

    assert response.status_code == 200
    assert client.cookies[_COOKIE] != old_cookie
    data = _data(response.json())
    assert data["session_expires_at"] == _data(login.json())["session_expires_at"]
    me = await client.get(_ME_URL, headers=_bearer(response))
    assert me.status_code == 200


async def test_refresh_reused_old_cookie_ends_session(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    await _login(client, "user@example.com")
    old_cookie = client.cookies[_COOKIE]
    await client.post(_REFRESH_URL)
    new_cookie = client.cookies[_COOKIE]

    client.cookies.set(_COOKIE, old_cookie)
    reused = await client.post(_REFRESH_URL)
    client.cookies.set(_COOKIE, new_cookie)
    after_reuse = await client.post(_REFRESH_URL)

    assert _error_code(reused) == "SESSION_EXPIRED"
    assert _deletes_refresh_cookie(reused)
    # 이전 토큰이 다시 쓰였으므로 새 토큰까지 막힌다
    assert _error_code(after_reuse) == "SESSION_EXPIRED"
    assert _deletes_refresh_cookie(after_reuse)
    session = await AuthSession.get(account_id=account.id)
    assert session.revoked_reason == SessionRevokeReason.REUSE_DETECTED


async def test_refresh_without_cookie_returns_session_expired(client: AsyncClient) -> None:
    response = await client.post(_REFRESH_URL)

    assert response.status_code == 401
    assert _error_code(response) == "SESSION_EXPIRED"
    # 지울 쿠키가 없다
    assert "set-cookie" not in response.headers


async def test_refresh_after_session_end_time_returns_session_expired(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    await _login(client, "user@example.com")
    await AuthSession.filter(account_id=account.id).update(
        expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )

    response = await client.post(_REFRESH_URL)

    assert _error_code(response) == "SESSION_EXPIRED"
    assert _deletes_refresh_cookie(response)


async def test_logout_rejects_same_access_token_and_refresh(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    login = await _login(client, "user@example.com")
    cookie = client.cookies[_COOKIE]

    response = await client.post(_LOGOUT_URL, headers=_bearer(login))

    assert response.status_code == 200
    assert f"{_COOKIE}=" in response.headers["set-cookie"]
    # 액세스 토큰은 아직 만료 전이지만 세션이 끝나 거절된다 (SS-04)
    me = await client.get(_ME_URL, headers=_bearer(login))
    assert _error_code(me) == "UNAUTHENTICATED"
    client.cookies.set(_COOKIE, cookie)
    refresh = await client.post(_REFRESH_URL)
    assert _error_code(refresh) == "SESSION_EXPIRED"
    session = await AuthSession.get(account_id=account.id)
    assert session.revoked_reason == SessionRevokeReason.LOGOUT


async def test_stopped_after_login_rejects_access_token_and_refresh(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    login = await _login(client, "user@example.com")
    await Account.filter(id=account.id).update(status=AccountStatus.STOPPED)

    me = await client.get(_ME_URL, headers=_bearer(login))
    refresh = await client.post(_REFRESH_URL)

    assert _error_code(me) == "UNAUTHENTICATED"
    assert _error_code(refresh) == "ACCOUNT_STOPPED"
    assert _deletes_refresh_cookie(refresh)


async def test_login_while_logged_in_returns_duplicate_session_and_keeps_first(
    client: AsyncClient,
) -> None:
    await create_account(email="user@example.com")
    first = await _login(client, "user@example.com")

    second = await _login(client, "user@example.com")

    assert second.status_code == 409
    assert _error_code(second) == "DUPLICATE_SESSION"
    assert "set-cookie" not in second.headers
    me = await client.get(_ME_URL, headers=_bearer(first))
    assert me.status_code == 200


async def test_login_wrong_password_while_logged_in_returns_login_failed(
    client: AsyncClient,
) -> None:
    await create_account(email="user@example.com")
    await _login(client, "user@example.com")

    response = await client.post(
        _LOGIN_URL,
        json={"email": "user@example.com", "password": WEAK_PASSWORD, "end_previous_session": True},
    )

    assert _error_code(response) == "LOGIN_FAILED"


async def test_login_confirmed_ends_previous_session(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    first = await _login(client, "user@example.com")
    first_cookie = client.cookies[_COOKIE]

    second = await client.post(
        _LOGIN_URL,
        json={"email": "user@example.com", "password": PASSWORD, "end_previous_session": True},
    )

    assert second.status_code == 200
    me_first = await client.get(_ME_URL, headers=_bearer(first))
    assert _error_code(me_first) == "UNAUTHENTICATED"
    me_second = await client.get(_ME_URL, headers=_bearer(second))
    assert me_second.status_code == 200
    second_cookie = client.cookies[_COOKIE]
    client.cookies.set(_COOKIE, first_cookie)
    refresh_first = await client.post(_REFRESH_URL)
    assert _error_code(refresh_first) == "SESSION_REPLACED"
    assert _deletes_refresh_cookie(refresh_first)
    client.cookies.set(_COOKIE, second_cookie)
    refresh_second = await client.post(_REFRESH_URL)
    assert refresh_second.status_code == 200
    assert not _deletes_refresh_cookie(refresh_second)
    sessions = await AuthSession.filter(account_id=account.id).order_by("id")
    assert [session.revoked_reason for session in sessions] == [
        SessionRevokeReason.NEW_LOGIN,
        None,
    ]


async def test_refresh_after_session_replaced_shows_replaced_only_once(client: AsyncClient) -> None:
    await create_account(email="user@example.com")
    await _login(client, "user@example.com")
    first_cookie = client.cookies[_COOKIE]
    await client.post(
        _LOGIN_URL,
        json={"email": "user@example.com", "password": PASSWORD, "end_previous_session": True},
    )
    # 이전 로그인의 브라우저: 첫 로그인 쿠키만 가졌다
    client.cookies.clear()
    # 서버가 준 쿠키와 같은 도메인·경로로 넣어야 서버의 쿠키 지우기가 이 쿠키에 걸린다
    client.cookies.set(_COOKIE, first_cookie, domain="test.local", path="/api/v1/auth")

    first_reload = await client.post(_REFRESH_URL)
    second_reload = await client.post(_REFRESH_URL)

    assert _error_code(first_reload) == "SESSION_REPLACED"
    # 쿠키가 지워져 다음 새로고침에는 안내 없이 로그인 화면으로 간다
    assert _COOKIE not in client.cookies
    assert _error_code(second_reload) == "SESSION_EXPIRED"


async def test_login_after_logout_needs_no_confirmation(client: AsyncClient) -> None:
    await create_account(email="user@example.com")
    first = await _login(client, "user@example.com")
    await client.post(_LOGOUT_URL, headers=_bearer(first))

    second = await _login(client, "user@example.com")

    assert second.status_code == 200


async def test_login_twice_at_same_time_creates_one_session(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")

    responses = await asyncio.gather(
        _login(client, "user@example.com"), _login(client, "user@example.com")
    )

    assert sorted(response.status_code for response in responses) == [200, 409]
    assert await AuthSession.filter(account_id=account.id).count() == 1


async def test_extend_near_end_moves_session_end_three_hours_ahead(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    await _login(client, "user@example.com")
    await AuthSession.filter(account_id=account.id).update(
        expires_at=datetime.now(UTC) + timedelta(minutes=5)
    )
    old_cookie = client.cookies[_COOKIE]
    before = datetime.now(UTC)

    response = await client.post(_EXTEND_URL)

    assert response.status_code == 200
    session = await AuthSession.get(account_id=account.id)
    assert session.expires_at >= before + timedelta(hours=3) - timedelta(seconds=1)
    # 응답 시각은 초 단위까지만 내보낸다
    response_expires_at = datetime.fromisoformat(_data(response.json())["session_expires_at"])
    assert response_expires_at == session.expires_at.replace(microsecond=0)
    assert client.cookies[_COOKIE] != old_cookie
    me = await client.get(_ME_URL, headers=_bearer(response))
    assert me.status_code == 200


async def test_extend_then_old_cookie_reused_ends_session(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    await _login(client, "user@example.com")
    old_cookie = client.cookies[_COOKIE]
    await client.post(_EXTEND_URL)

    client.cookies.set(_COOKIE, old_cookie)
    reused = await client.post(_EXTEND_URL)

    assert _error_code(reused) == "SESSION_EXPIRED"
    assert _deletes_refresh_cookie(reused)
    session = await AuthSession.get(account_id=account.id)
    assert session.revoked_reason == SessionRevokeReason.REUSE_DETECTED


async def test_extend_after_session_end_returns_session_expired(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    await _login(client, "user@example.com")
    await AuthSession.filter(account_id=account.id).update(
        expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )

    response = await client.post(_EXTEND_URL)

    assert response.status_code == 401
    assert _error_code(response) == "SESSION_EXPIRED"
    assert _deletes_refresh_cookie(response)


async def test_extend_without_cookie_returns_session_expired(client: AsyncClient) -> None:
    response = await client.post(_EXTEND_URL)

    assert _error_code(response) == "SESSION_EXPIRED"


async def _fail(client: AsyncClient, email: str, times: int) -> list[str]:
    codes = []
    for _ in range(times):
        response = await client.post(_LOGIN_URL, json={"email": email, "password": WEAK_PASSWORD})
        codes.append(_error_code(response))
    return codes


async def test_login_five_failures_from_same_ip_locks_even_correct_password(
    client: AsyncClient,
) -> None:
    account = await create_account(email="user@example.com")

    codes = await _fail(client, "user@example.com", 5)
    correct = await _login(client, "user@example.com")

    assert codes == ["LOGIN_FAILED"] * 4 + ["LOGIN_LOCKED"]
    assert correct.status_code == 403
    assert _error_code(correct) == "LOGIN_LOCKED"
    locked_until = correct.json()["error"]["details"][0]["locked_until"]
    assert locked_until.endswith("+09:00")
    failure = await LoginFailure.filter(email="user@example.com").first()
    assert failure is not None
    assert failure.account_id == account.id


async def test_login_ip_lock_does_not_block_other_ip(client: AsyncClient, app: FastAPI) -> None:
    await create_account(email="user@example.com")
    await _fail(client, "user@example.com", 5)

    transport = ASGITransport(app=app, client=("10.0.0.2", 123))
    async with AsyncClient(transport=transport, base_url="http://test") as other_ip_client:
        response = await _login(other_ip_client, "user@example.com")

    assert response.status_code == 200


async def test_login_ten_failures_from_any_ip_locks_email_everywhere(
    client: AsyncClient, app: FastAPI
) -> None:
    await create_account(email="user@example.com")
    now = datetime.now(UTC)
    for index in range(9):
        await LoginFailure.create(
            email="user@example.com", ip_address=f"10.0.1.{index}", failed_at=now
        )

    tenth = await _fail(client, "user@example.com", 1)
    transport = ASGITransport(app=app, client=("10.0.0.2", 123))
    async with AsyncClient(transport=transport, base_url="http://test") as other_ip_client:
        other_ip = await _login(other_ip_client, "user@example.com")

    assert tenth == ["LOGIN_LOCKED"]
    assert _error_code(other_ip) == "LOGIN_LOCKED"


async def test_login_missing_email_locks_same_as_existing(client: AsyncClient) -> None:
    codes = await _fail(client, "missing@example.com", 5)

    assert codes == ["LOGIN_FAILED"] * 4 + ["LOGIN_LOCKED"]


async def test_login_after_lock_ends_succeeds(client: AsyncClient) -> None:
    await create_account(email="user@example.com")
    await _fail(client, "user@example.com", 5)
    await LoginLock.filter(email="user@example.com").update(
        locked_until=datetime.now(UTC) - timedelta(seconds=1)
    )

    response = await _login(client, "user@example.com")

    assert response.status_code == 200
    assert await LoginFailure.filter(email="user@example.com").count() == 0


async def test_login_success_resets_failure_count(client: AsyncClient) -> None:
    await create_account(email="user@example.com")
    await _fail(client, "user@example.com", 4)
    login = await _login(client, "user@example.com")
    await client.post(_LOGOUT_URL, headers=_bearer(login))

    codes = await _fail(client, "user@example.com", 4)

    assert codes == ["LOGIN_FAILED"] * 4


async def test_login_stopped_account_correct_password_is_not_failure(
    client: AsyncClient,
) -> None:
    await create_account(email="user@example.com", status=AccountStatus.STOPPED)

    responses = [await _login(client, "user@example.com") for _ in range(5)]

    assert {_error_code(response) for response in responses} == {"ACCOUNT_STOPPED"}
    assert await LoginFailure.filter(email="user@example.com").count() == 0


async def test_login_flow_records_audit_logs_without_secrets(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    await _fail(client, "user@example.com", 1)
    login = await _login(client, "user@example.com")
    refresh_cookie = client.cookies[_COOKIE]
    access_token = _data(login.json())["access_token"]
    await client.post(_EXTEND_URL)
    extended_cookie = client.cookies[_COOKIE]
    await client.post(_LOGOUT_URL, headers=_bearer(login))

    audit_logs = await AuditLog.all().order_by("id")

    assert [(log.event, log.reason) for log in audit_logs] == [
        (AuditEvent.LOGIN_FAILED, AuditReason.WRONG_CREDENTIAL),
        (AuditEvent.LOGIN_SUCCEEDED, None),
        (AuditEvent.SESSION_EXTENDED, None),
        (AuditEvent.LOGOUT, None),
    ]
    assert all(log.target_account_id == account.id for log in audit_logs)
    assert all(log.ip_address == "127.0.0.1" and log.request_id for log in audit_logs)
    # 비밀번호·토큰·쿠키 값은 어느 칸에도 없다 (AU-02)
    stored = " ".join(
        str(getattr(log, field))
        for log in audit_logs
        for field in AuditLog._meta.db_fields
        if getattr(log, field) is not None
    )
    for secret in [PASSWORD, WEAK_PASSWORD, access_token, refresh_cookie, extended_cookie]:
        assert secret not in stored


async def test_login_duplicate_session_rejection_is_recorded(client: AsyncClient) -> None:
    await create_account(email="user@example.com")
    await _login(client, "user@example.com")

    await _login(client, "user@example.com")

    last = await AuditLog.all().order_by("-id").first()
    assert last is not None
    assert (last.event, last.reason) == (AuditEvent.LOGIN_REJECTED, AuditReason.DUPLICATE_SESSION)


async def _login_admin(client: AsyncClient) -> dict[str, str]:
    account = await create_account(account_type=AccountType.ADMIN)
    return _bearer(await _login(client, account.email))


async def test_admin_without_totp_is_blocked_until_registered(client: AsyncClient) -> None:
    headers = await _login_admin(client)

    blocked = await client.get(_ME_URL, headers=headers)
    setup = await client.post(_TOTP_SETUP_URL, headers=headers)
    secret = _data(setup.json())["secret"]
    confirm = await client.post(
        _TOTP_CONFIRM_URL,
        headers=headers,
        json={"secret": secret, "code": pyotp.TOTP(secret).now()},
    )
    allowed = await client.get(_ME_URL, headers=headers)

    assert (blocked.status_code, _error_code(blocked)) == (403, "TOTP_SETUP_REQUIRED")
    assert setup.status_code == 200
    assert setup.headers["cache-control"] == "no-store"
    assert confirm.status_code == 200
    assert allowed.status_code == 200


async def test_totp_setup_returns_uri_with_account_and_saves_nothing(
    client: AsyncClient,
) -> None:
    headers = await _login_admin(client)

    response = await client.post(_TOTP_SETUP_URL, headers=headers)

    data = _data(response.json())
    assert data["otpauth_uri"].startswith("otpauth://totp/Kindoc%20Care%20Pathway:")
    assert f"secret={data['secret']}" in data["otpauth_uri"]
    account = await Account.get(account_type=AccountType.ADMIN)
    assert account.totp_secret_encrypted is None
    assert account.totp_registered_at is None


async def test_totp_confirm_saves_encrypted_secret_and_records(client: AsyncClient) -> None:
    headers = await _login_admin(client)
    secret = _data((await client.post(_TOTP_SETUP_URL, headers=headers)).json())["secret"]

    await client.post(
        _TOTP_CONFIRM_URL,
        headers=headers,
        json={"secret": secret, "code": pyotp.TOTP(secret).now()},
    )

    account = await Account.get(account_type=AccountType.ADMIN)
    assert account.totp_secret_encrypted is not None
    assert secret not in account.totp_secret_encrypted
    assert account.totp_registered_at is not None
    assert account.totp_last_used_step is not None
    last = await AuditLog.all().order_by("-id").first()
    assert last is not None
    assert (last.event, last.actor_account_id, last.target_account_id) == (
        AuditEvent.TOTP_REGISTERED,
        account.id,
        account.id,
    )


async def test_totp_confirm_wrong_code_returns_422_and_saves_nothing(
    client: AsyncClient,
) -> None:
    headers = await _login_admin(client)
    secret = _data((await client.post(_TOTP_SETUP_URL, headers=headers)).json())["secret"]
    wrong_code = pyotp.TOTP(secret).at(datetime.now(UTC) - timedelta(minutes=5))

    response = await client.post(
        _TOTP_CONFIRM_URL, headers=headers, json={"secret": secret, "code": wrong_code}
    )

    assert (response.status_code, _error_code(response)) == (422, "TOTP_CONFIRM_FAILED")
    account = await Account.get(account_type=AccountType.ADMIN)
    assert account.totp_registered_at is None


async def test_totp_setup_and_confirm_after_registration_return_conflict(
    client: AsyncClient,
) -> None:
    headers = await _login_admin(client)
    secret = _data((await client.post(_TOTP_SETUP_URL, headers=headers)).json())["secret"]
    await client.post(
        _TOTP_CONFIRM_URL,
        headers=headers,
        json={"secret": secret, "code": pyotp.TOTP(secret).now()},
    )
    other_secret = pyotp.random_base32(length=32)

    setup = await client.post(_TOTP_SETUP_URL, headers=headers)
    confirm = await client.post(
        _TOTP_CONFIRM_URL,
        headers=headers,
        json={"secret": other_secret, "code": pyotp.TOTP(other_secret).now()},
    )

    assert (setup.status_code, _error_code(setup)) == (409, "TOTP_ALREADY_REGISTERED")
    assert (confirm.status_code, _error_code(confirm)) == (409, "TOTP_ALREADY_REGISTERED")
    account = await Account.get(account_type=AccountType.ADMIN)
    assert account.totp_last_used_step is not None


@pytest.mark.parametrize(
    "body",
    [
        {"secret": "short", "code": "123456"},  # pragma: allowlist secret (모양이 틀린 값)
        {"secret": "a" * 32, "code": "123456"},
        {"secret": "A" * 32, "code": "12345"},
        {"secret": "A" * 32, "code": "12345a"},
    ],
)
async def test_totp_confirm_malformed_body_returns_validation_error(
    client: AsyncClient, body: dict[str, str]
) -> None:
    headers = await _login_admin(client)

    response = await client.post(_TOTP_CONFIRM_URL, headers=headers, json=body)

    assert (response.status_code, _error_code(response)) == (400, "VALIDATION_ERROR")


async def test_admin_without_totp_can_logout(client: AsyncClient) -> None:
    headers = await _login_admin(client)

    response = await client.post(_LOGOUT_URL, headers=headers)

    assert response.status_code == 200


async def test_user_without_totp_is_not_blocked(client: AsyncClient) -> None:
    # 병원 담당자는 2차 인증이 선택이다 (LG-03)
    account = await create_account()
    headers = _bearer(await _login(client, account.email))

    response = await client.get(_ME_URL, headers=headers)

    assert response.status_code == 200


async def test_totp_setup_without_login_returns_unauthenticated(client: AsyncClient) -> None:
    response = await client.post(_TOTP_SETUP_URL)

    assert (response.status_code, _error_code(response)) == (401, "UNAUTHENTICATED")


async def _register_admin_totp(client: AsyncClient) -> tuple[Account, pyotp.TOTP]:
    """2차 인증을 등록한 관리자를 만들고 로그아웃해 둔다. 등록 때 쓴 구간은 이미 쓴 것이 된다."""
    account = await create_account(account_type=AccountType.ADMIN)
    headers = _bearer(await _login(client, account.email))
    secret = _data((await client.post(_TOTP_SETUP_URL, headers=headers)).json())["secret"]
    totp = pyotp.TOTP(secret)
    await client.post(
        _TOTP_CONFIRM_URL, headers=headers, json={"secret": secret, "code": totp.now()}
    )
    await client.post(_LOGOUT_URL, headers=headers)
    # 등록 때 쓴 구간 뒤의 번호만 받으므로, 다음 구간에 있는 것처럼 마지막 구간을 하나 앞으로 돌린다
    await Account.filter(id=account.id).update(
        totp_last_used_step=totp.timecode(datetime.now(UTC)) - 1
    )
    return account, totp


async def _login_with_totp(client: AsyncClient, email: str, code: str | None) -> Response:
    body: dict[str, Any] = {"email": email, "password": PASSWORD}
    if code is not None:
        body["totp_code"] = code
    return await client.post(_LOGIN_URL, json=body)


async def test_login_totp_registered_requires_code_then_succeeds(client: AsyncClient) -> None:
    account, totp = await _register_admin_totp(client)

    without_code = await _login_with_totp(client, account.email, None)
    with_code = await _login_with_totp(client, account.email, totp.now())

    assert (without_code.status_code, _error_code(without_code)) == (401, "TOTP_REQUIRED")
    assert "set-cookie" not in without_code.headers
    assert with_code.status_code == 200
    me = await client.get(_ME_URL, headers=_bearer(with_code))
    assert _data(me.json())["is_totp_registered"] is True
    events = [log.event for log in await AuditLog.filter(target_account_id=account.id)]
    assert events[-2:] == [AuditEvent.LOGIN_SUCCEEDED, AuditEvent.TOTP_VERIFIED]


async def test_login_totp_same_code_twice_rejects_second(client: AsyncClient) -> None:
    account, totp = await _register_admin_totp(client)
    code = totp.now()
    first = await _login_with_totp(client, account.email, code)
    await client.post(_LOGOUT_URL, headers=_bearer(first))

    second = await _login_with_totp(client, account.email, code)

    assert first.status_code == 200
    assert (second.status_code, _error_code(second)) == (401, "TOTP_INVALID")


async def test_login_totp_five_wrong_codes_lock_even_correct_code(client: AsyncClient) -> None:
    account, totp = await _register_admin_totp(client)
    wrong_code = totp.at(datetime.now(UTC) - timedelta(minutes=5))

    codes = [
        _error_code(await _login_with_totp(client, account.email, wrong_code)) for _ in range(5)
    ]
    after = await _login_with_totp(client, account.email, totp.now())

    assert codes == ["TOTP_INVALID"] * 4 + ["LOGIN_LOCKED"]
    assert (after.status_code, _error_code(after)) == (403, "LOGIN_LOCKED")
    failed = await AuditLog.filter(event=AuditEvent.TOTP_FAILED, target_account_id=account.id)
    assert {log.reason for log in failed} == {AuditReason.WRONG_TOTP_CODE}


async def test_login_totp_correct_password_does_not_reset_code_failures(
    client: AsyncClient,
) -> None:
    # 비밀번호만 맞고 번호를 묻는 단계에서 멈추면 지난 실패가 지워지지 않는다
    account, totp = await _register_admin_totp(client)
    wrong_code = totp.at(datetime.now(UTC) - timedelta(minutes=5))
    for _ in range(3):
        await _login_with_totp(client, account.email, wrong_code)

    await _login_with_totp(client, account.email, None)

    assert await LoginFailure.filter(email=account.email).count() == 3


async def test_login_totp_duplicate_session_retry_with_same_code_succeeds(
    client: AsyncClient,
) -> None:
    account, totp = await _register_admin_totp(client)
    await _login_with_totp(client, account.email, totp.now())
    await Account.filter(id=account.id).update(
        totp_last_used_step=totp.timecode(datetime.now(UTC)) - 1
    )
    code = totp.now()

    duplicate = await _login_with_totp(client, account.email, code)
    retry = await client.post(
        _LOGIN_URL,
        json={
            "email": account.email,
            "password": PASSWORD,
            "totp_code": code,
            "end_previous_session": True,
        },
    )

    assert (duplicate.status_code, _error_code(duplicate)) == (409, "DUPLICATE_SESSION")
    assert retry.status_code == 200


async def _change_password(
    client: AsyncClient, headers: dict[str, str], current: str, new: str
) -> Response:
    return await client.patch(
        _PASSWORD_URL, headers=headers, json={"current_password": current, "new_password": new}
    )


async def test_change_password_ends_all_sessions_and_new_password_works(
    client: AsyncClient,
) -> None:
    account = await create_account(email="user@example.com")
    login = await _login(client, account.email)
    headers = _bearer(login)

    response = await _change_password(client, headers, PASSWORD, _NEW_PASSWORD)

    assert response.status_code == 200
    assert response.headers["set-cookie"].startswith(f'{_COOKIE}=""')
    me = await client.get(_ME_URL, headers=headers)
    assert (me.status_code, _error_code(me)) == (401, "UNAUTHENTICATED")
    session = await AuthSession.get(account_id=account.id)
    assert session.revoked_reason == SessionRevokeReason.CREDENTIAL_CHANGED
    old = await _login(client, account.email)
    new = await client.post(_LOGIN_URL, json={"email": account.email, "password": _NEW_PASSWORD})
    assert _error_code(old) == "LOGIN_FAILED"
    assert new.status_code == 200
    events = [log.event for log in await AuditLog.filter(target_account_id=account.id)]
    assert AuditEvent.CREDENTIAL_CHANGED in events


async def test_change_password_wrong_current_returns_422_and_locks_after_five(
    client: AsyncClient,
) -> None:
    account = await create_account(email="user@example.com")
    headers = _bearer(await _login(client, account.email))

    codes = [
        _error_code(await _change_password(client, headers, "Wrong1!pw", _NEW_PASSWORD))
        for _ in range(5)
    ]
    after = await _change_password(client, headers, PASSWORD, _NEW_PASSWORD)

    assert codes == ["CURRENT_PASSWORD_MISMATCH"] * 4 + ["LOGIN_LOCKED"]
    assert (after.status_code, _error_code(after)) == (403, "LOGIN_LOCKED")
    saved = await Account.get(id=account.id)
    assert saved.password_hash == account.password_hash


@pytest.mark.parametrize(
    ("new_password", "code"),
    [(PASSWORD, "PASSWORD_REUSED"), (WEAK_PASSWORD, "PASSWORD_POLICY_VIOLATION")],
)
async def test_change_password_rejected_new_password_keeps_session(
    client: AsyncClient, new_password: str, code: str
) -> None:
    account = await create_account(email="user@example.com")
    await PasswordHistory.create(account=account, password_hash=account.password_hash)
    headers = _bearer(await _login(client, account.email))

    response = await _change_password(client, headers, PASSWORD, new_password)

    assert (response.status_code, _error_code(response)) == (422, code)
    assert (await client.get(_ME_URL, headers=headers)).status_code == 200
    last = await AuditLog.all().order_by("-id").first()
    assert last is not None
    assert last.event == AuditEvent.CREDENTIAL_CHANGE_FAILED


async def test_change_password_allows_password_older_than_history_count(
    client: AsyncClient,
) -> None:
    # 재사용 금지는 최근 3개(지금 비밀번호 포함)까지다
    account = await create_account(email="user@example.com")
    await PasswordHistory.create(account=account, password_hash=account.password_hash)
    passwords = [PASSWORD, "Second2@pw", "Third3#pw", "Fourth4$pw"]  # pragma: allowlist secret
    for current, new in itertools.pairwise(passwords):
        login = await client.post(_LOGIN_URL, json={"email": account.email, "password": current})
        assert (await _change_password(client, _bearer(login), current, new)).status_code == 200
    login = await client.post(_LOGIN_URL, json={"email": account.email, "password": passwords[-1]})

    response = await _change_password(client, _bearer(login), passwords[-1], PASSWORD)

    assert response.status_code == 200


async def test_change_password_without_login_returns_unauthenticated(client: AsyncClient) -> None:
    response = await client.patch(
        _PASSWORD_URL, json={"current_password": PASSWORD, "new_password": _NEW_PASSWORD}
    )

    assert (response.status_code, _error_code(response)) == (401, "UNAUTHENTICATED")


async def _login_password_reset_account(
    client: AsyncClient, account_type: AccountType = AccountType.USER
) -> tuple[Account, dict[str, str]]:
    """비밀번호가 초기화되어 바꿔야 하는 계정으로 로그인한다."""
    account = await create_account(account_type=account_type)
    await Account.filter(id=account.id).update(password_change_required=True)
    await PasswordHistory.create(account=account, password_hash=account.password_hash)
    return account, _bearer(await _login(client, account.email))


async def test_password_change_required_blocks_other_apis_until_changed(
    client: AsyncClient,
) -> None:
    account, headers = await _login_password_reset_account(client)

    me = await client.get(_ME_URL, headers=headers)
    setup = await client.post(_TOTP_SETUP_URL, headers=headers)
    changed = await _change_password(client, headers, PASSWORD, _NEW_PASSWORD)
    login = await client.post(_LOGIN_URL, json={"email": account.email, "password": _NEW_PASSWORD})
    after = await client.get(_ME_URL, headers=_bearer(login))

    assert (me.status_code, _error_code(me)) == (403, "PASSWORD_CHANGE_REQUIRED")
    assert (setup.status_code, _error_code(setup)) == (403, "PASSWORD_CHANGE_REQUIRED")
    assert changed.status_code == 200
    assert after.status_code == 200


async def test_password_change_required_can_logout(client: AsyncClient) -> None:
    _, headers = await _login_password_reset_account(client)

    response = await client.post(_LOGOUT_URL, headers=headers)

    assert response.status_code == 200


async def test_admin_reset_without_totp_changes_password_then_registers_totp(
    client: AsyncClient,
) -> None:
    account, headers = await _login_password_reset_account(client, AccountType.ADMIN)

    before = await client.get(_ME_URL, headers=headers)
    await _change_password(client, headers, PASSWORD, _NEW_PASSWORD)
    login = await client.post(_LOGIN_URL, json={"email": account.email, "password": _NEW_PASSWORD})
    after = await client.get(_ME_URL, headers=_bearer(login))

    assert _error_code(before) == "PASSWORD_CHANGE_REQUIRED"
    assert _error_code(after) == "TOTP_SETUP_REQUIRED"


async def test_login_inactive_account_blocked_until_released(client: AsyncClient) -> None:
    account = await create_account(email="user@example.com")
    long_ago = datetime.now(UTC) - timedelta(days=91)
    await Account.filter(id=account.id).update(created_at=long_ago, last_login_at=long_ago)

    blocked = await _login(client, account.email)
    await Account.filter(id=account.id).update(inactivity_released_at=datetime.now(UTC))
    released = await _login(client, account.email)

    assert (blocked.status_code, _error_code(blocked)) == (403, "ACCOUNT_INACTIVE")
    assert await LoginFailure.filter(email=account.email).count() == 0
    rejected = await AuditLog.filter(event=AuditEvent.LOGIN_REJECTED).first()
    assert rejected is not None
    assert rejected.reason == AuditReason.ACCOUNT_INACTIVE
    assert released.status_code == 200
    me = _data((await client.get(_ME_URL, headers=_bearer(released))).json())
    assert me["last_active_at"].endswith("+09:00")


async def test_login_inactive_account_wrong_password_is_login_failed(
    client: AsyncClient,
) -> None:
    # 비밀번호가 틀리면 차단 여부를 알리지 않는다
    account = await create_account(email="user@example.com")
    long_ago = datetime.now(UTC) - timedelta(days=91)
    await Account.filter(id=account.id).update(created_at=long_ago, last_login_at=long_ago)

    wrong_password = "Wrong1!pw"  # pragma: allowlist secret (틀린 값)

    response = await client.post(
        _LOGIN_URL, json={"email": account.email, "password": wrong_password}
    )

    assert (response.status_code, _error_code(response)) == (401, "LOGIN_FAILED")
