"""로그인 감사 기록 통합 테스트 — 요청 뒤 audit_logs 에 남은 행과, 기록 실패 때 되돌림을 본다."""

from http.cookies import SimpleCookie

import pytest
from httpx import AsyncClient, Response
from pytest_mock import MockerFixture

from app.audit_logs.repository import AuditLogRepository
from app.auth.router import REFRESH_COOKIE_NAME
from app.db.models import Account, AuditLog
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.logins import post_login

_HEADERS = {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"}
_WRONG_PASSWORD = "wrong-password"  # pragma: allowlist secret


async def _login(
    client: AsyncClient, *, password: str = PASSWORD, is_force: bool = False
) -> Response:
    return await post_login(
        client,
        json={"email": "kim@kindoc.care", "password": password, "isForce": is_force},
        headers=_HEADERS,
    )


async def _logs(action: AuditAction) -> list[AuditLog]:
    return await AuditLog.filter(action=action).order_by("id")


async def test_login_success_saves_log_by_account(client: AsyncClient) -> None:
    account = await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=(await create_checkup_center()).id,
    )

    await _login(client)

    [log] = await _logs(AuditAction.LOGIN_SUCCEEDED)
    assert (log.actor_account_id, log.actor_name, log.actor_type, log.center_id) == (
        account.id,
        "홍길동",
        AuditActorType.USER,
        account.center_id,
    )
    assert (log.target_type, log.target_id, log.reason) == (
        AuditTargetType.ACCOUNT,
        str(account.id),
        None,
    )
    assert (log.login_email, log.ip_address, log.user_agent) == (
        "kim@kindoc.care",
        "198.51.100.9",
        "Chrome/1",
    )
    assert log.request_id is not None


async def test_login_wrong_password_saves_anonymous_log_with_target(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")

    await _login(client, password=_WRONG_PASSWORD)

    [log] = await _logs(AuditAction.LOGIN_FAILED)
    assert (log.actor_account_id, log.actor_type) == (None, AuditActorType.ANONYMOUS)
    assert (log.target_id, log.reason, log.login_email) == (
        str(account.id),
        "WRONG_CREDENTIAL",
        "kim@kindoc.care",
    )


async def test_login_unknown_email_saves_anonymous_log_without_target(
    client: AsyncClient,
) -> None:
    await _login(client)

    [log] = await _logs(AuditAction.LOGIN_FAILED)
    assert (log.actor_type, log.target_id, log.reason, log.login_email) == (
        AuditActorType.ANONYMOUS,
        None,
        "UNKNOWN_EMAIL",
        "kim@kindoc.care",
    )


@pytest.mark.parametrize(
    ("is_active", "has_session", "reason"),
    [(False, False, "ACCOUNT_STOPPED"), (True, True, "DUPLICATE_SESSION")],
)
async def test_login_rejected_saves_anonymous_log_with_reason(
    client: AsyncClient, is_active: bool, has_session: bool, reason: str
) -> None:
    account = await create_account(email="kim@kindoc.care", is_active=is_active)
    if has_session:
        await _login(client)

    await _login(client)

    [log] = await _logs(AuditAction.LOGIN_REJECTED)
    assert (log.actor_type, log.target_id, log.reason) == (
        AuditActorType.ANONYMOUS,
        str(account.id),
        reason,
    )


async def test_login_force_saves_new_login_reason(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    await _login(client)

    await _login(client, is_force=True)

    first, second = await _logs(AuditAction.LOGIN_SUCCEEDED)
    assert (first.reason, second.reason) == (None, "NEW_LOGIN")


async def test_logout_saves_log_by_account(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    access_token = (await _login(client)).json()["data"]["accessToken"]

    await client.post(
        "/api/v1/auth/logout", headers=_HEADERS | {"Authorization": f"Bearer {access_token}"}
    )

    [log] = await _logs(AuditAction.LOGOUT)
    assert (log.actor_account_id, log.actor_type, log.target_id) == (
        account.id,
        AuditActorType.ADMIN,
        str(account.id),
    )
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")


async def test_refresh_used_cookie_saves_session_replaced_with_target(
    client: AsyncClient,
) -> None:
    account = await create_account(email="kim@kindoc.care")
    response = await _login(client)
    used = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    cookie = {"Cookie": f"{REFRESH_COOKIE_NAME}={used}"}
    await client.post("/api/v1/auth/refresh", headers=_HEADERS | cookie)

    await client.post("/api/v1/auth/refresh", headers=_HEADERS | cookie)

    [log] = await _logs(AuditAction.REFRESH_FAILED)
    assert (log.actor_type, log.target_id, log.reason) == (
        AuditActorType.ANONYMOUS,
        str(account.id),
        "SESSION_REPLACED",
    )


async def test_refresh_success_saves_no_log(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    response = await _login(client)
    current = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value

    await client.post(
        "/api/v1/auth/refresh", headers=_HEADERS | {"Cookie": f"{REFRESH_COOKIE_NAME}={current}"}
    )

    assert await _logs(AuditAction.REFRESH_FAILED) == []
    # 로그인 때 남은 두 건뿐이다 (관리자라 2차 인증 확인도 남는다).
    assert {log.action for log in await AuditLog.all()} == {
        AuditAction.LOGIN_SUCCEEDED,
        AuditAction.TOTP_VERIFIED,
    }


async def test_login_log_save_fails_does_not_save_refresh_token(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    # 기록 없이 로그인이 끝나면 안 된다. 기록이 실패하면 리프레시 토큰 저장도 되돌린다.
    account = await create_account(email="kim@kindoc.care")
    mocker.patch.object(AuditLogRepository, "create_audit_log", side_effect=RuntimeError("db down"))

    response = await _login(client)

    assert response.status_code == 500
    saved = await Account.get(id=account.id)
    assert (saved.refresh_token_hash, saved.last_visit_at) == ("", None)


async def test_logout_log_save_fails_keeps_refresh_token(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    account = await create_account(email="kim@kindoc.care")
    access_token = (await _login(client)).json()["data"]["accessToken"]
    logged_in = await Account.get(id=account.id)
    mocker.patch.object(AuditLogRepository, "create_audit_log", side_effect=RuntimeError("db down"))

    response = await client.post(
        "/api/v1/auth/logout", headers={"Authorization": f"Bearer {access_token}"}
    )

    assert response.status_code == 500
    assert (await Account.get(id=account.id)).refresh_token_hash == logged_in.refresh_token_hash
