"""비밀번호 변경 통합 테스트 — HTTP 요청부터 계정·이력·감사 기록 저장까지 본다."""

from http.cookies import SimpleCookie

import pytest
from httpx import AsyncClient, Response
from pytest_mock import MockerFixture

from app.audit_logs.repository import AuditLogRepository
from app.auth.router import REFRESH_COOKIE_NAME
from app.db.models import Account, AuditLog, LoginFailure, PasswordHistory
from app.enums.audit_logs import AuditAction, AuditActorType, AuditReason
from app.lib.passwords import verify_password
from app.lib.tokens import hash_token
from tests.factories.accounts import PASSWORD, PASSWORD_HASH, create_account

_LOGIN_URL = "/api/v1/auth/login"
_PASSWORD_URL = "/api/v1/auth/password"  # pragma: allowlist secret
_REFRESH_URL = "/api/v1/auth/refresh"
_ME_URL = "/api/v1/accounts/me"
_HEADERS = {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"}
# 테스트 전용 값
_SECOND_PASSWORD = "Second2@pass"  # pragma: allowlist secret
_THIRD_PASSWORD = "Third3#pass"  # pragma: allowlist secret
_FOURTH_PASSWORD = "Fourth4$pass"  # pragma: allowlist secret


async def _login(client: AsyncClient, password: str = PASSWORD) -> tuple[str, str]:
    """로그인하고 액세스 토큰과 리프레시 토큰 쿠키 값을 돌려준다."""
    response = await client.post(
        _LOGIN_URL, json={"email": "kim@kindoc.care", "password": password, "isForce": True}
    )
    refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    return response.json()["data"]["accessToken"], refresh_token


async def _change(
    client: AsyncClient, access_token: str, current_password: str, new_password: str
) -> Response:
    return await client.post(
        _PASSWORD_URL,
        json={"currentPassword": current_password, "newPassword": new_password},
        headers={"Authorization": f"Bearer {access_token}", **_HEADERS},
    )


async def _change_from_login(
    client: AsyncClient, current_password: str, new_password: str
) -> Response:
    access_token, _ = await _login(client, current_password)
    return await _change(client, access_token, current_password, new_password)


async def test_change_password_valid_returns_new_tokens_and_cookie(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care", is_password_change_required=True)
    access_token, _ = await _login(client)

    response = await _change(client, access_token, PASSWORD, _SECOND_PASSWORD)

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
    # 바꾸기 전에는 변경이 필요한 계정이었지만, 바꿨으므로 거짓이다.
    assert data["isPasswordChangeRequired"] is False
    # 2차 인증을 등록한 관리자다.
    assert data["isTotpSetupRequired"] is False
    assert data["accessToken"] != access_token
    cookie = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME]
    assert (cookie["path"], cookie["max-age"], cookie["httponly"]) == (
        "/api/v1/auth",
        "3600",
        True,
    )
    saved = await Account.get(id=account.id)
    assert verify_password(_SECOND_PASSWORD, saved.password_hash)
    assert saved.is_password_change_required is False
    assert saved.refresh_token_hash == hash_token(cookie.value)
    # 바뀌기 전 비밀번호를 이력에 남긴다.
    histories = await PasswordHistory.filter(account_id=account.id)
    assert [history.password_hash for history in histories] == [PASSWORD_HASH]


async def test_change_password_valid_old_tokens_rejected_and_new_tokens_work(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")
    access_token, refresh_token = await _login(client)

    response = await _change(client, access_token, PASSWORD, _SECOND_PASSWORD)

    new_access_token = response.json()["data"]["accessToken"]
    new_refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    old_me = await client.get(_ME_URL, headers={"Authorization": f"Bearer {access_token}"})
    assert old_me.status_code == 401
    old_refresh = await client.post(
        _REFRESH_URL, headers={"Cookie": f"{REFRESH_COOKIE_NAME}={refresh_token}"}
    )
    assert old_refresh.status_code == 401
    new_me = await client.get(_ME_URL, headers={"Authorization": f"Bearer {new_access_token}"})
    assert new_me.status_code == 200
    new_refresh = await client.post(
        _REFRESH_URL, headers={"Cookie": f"{REFRESH_COOKIE_NAME}={new_refresh_token}"}
    )
    assert new_refresh.status_code == 200


async def test_change_password_then_login_needs_new_password(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care")
    await _change_from_login(client, PASSWORD, _SECOND_PASSWORD)

    old = await client.post(_LOGIN_URL, json={"email": "kim@kindoc.care", "password": PASSWORD})
    new = await client.post(
        _LOGIN_URL,
        json={"email": "kim@kindoc.care", "password": _SECOND_PASSWORD, "isForce": True},
    )

    assert old.status_code == 401
    assert new.status_code == 200


async def test_change_password_wrong_current_returns_400_without_lock_count(
    client: AsyncClient,
) -> None:
    account = await create_account(email="kim@kindoc.care")
    access_token, _ = await _login(client)

    response = await _change(client, access_token, "Wrong1234!", _SECOND_PASSWORD)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "CURRENT_PASSWORD_MISMATCH"
    assert (await Account.get(id=account.id)).password_hash == PASSWORD_HASH
    # 로그인한 본인의 실패라 로그인 잠금에는 세지 않는다.
    assert await LoginFailure.all().count() == 0


@pytest.mark.parametrize(
    "new_password",
    ["short1!", "abcdefgh1", "Abcdefg1! ", "가나다라마바1!"],
)
async def test_change_password_breaking_rule_returns_400_validation_error(
    client: AsyncClient, new_password: str
) -> None:
    await create_account(email="kim@kindoc.care")

    response = await _change_from_login(client, PASSWORD, new_password)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["body", "newPassword"]]
    # 규칙 위반은 감사 기록을 남기지 않는다.
    assert await AuditLog.filter(action=AuditAction.CREDENTIAL_CHANGE_FAILED).count() == 0


async def test_change_password_breaking_rule_with_wrong_current_returns_validation_error(
    client: AsyncClient,
) -> None:
    # 요청 검사가 현재 비밀번호 확인보다 먼저다.
    await create_account(email="kim@kindoc.care")
    access_token, _ = await _login(client)

    response = await _change(client, access_token, "Wrong1234!", "short")

    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_change_password_same_as_current_returns_422_password_reused(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")

    response = await _change_from_login(client, PASSWORD, PASSWORD)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PASSWORD_REUSED"


async def test_change_password_recent_two_rejected_and_third_oldest_allowed(
    client: AsyncClient,
) -> None:
    # 현재 포함 최근 3개(설정 기본값)를 다시 쓰지 못한다.
    await create_account(email="kim@kindoc.care")
    await _change_from_login(client, PASSWORD, _SECOND_PASSWORD)
    await _change_from_login(client, _SECOND_PASSWORD, _THIRD_PASSWORD)
    await _change_from_login(client, _THIRD_PASSWORD, _FOURTH_PASSWORD)

    second = await _change_from_login(client, _FOURTH_PASSWORD, _SECOND_PASSWORD)
    third = await _change_from_login(client, _FOURTH_PASSWORD, _THIRD_PASSWORD)
    first = await _change_from_login(client, _FOURTH_PASSWORD, PASSWORD)

    assert (second.status_code, third.status_code) == (422, 422)
    assert first.status_code == 200


async def test_change_password_keeps_only_previous_two_histories(client: AsyncClient) -> None:
    account = await create_account(email="kim@kindoc.care")
    await _change_from_login(client, PASSWORD, _SECOND_PASSWORD)
    await _change_from_login(client, _SECOND_PASSWORD, _THIRD_PASSWORD)

    await _change_from_login(client, _THIRD_PASSWORD, _FOURTH_PASSWORD)

    hashes = (
        await PasswordHistory.filter(account_id=account.id)
        .order_by("id")
        .values_list("password_hash", flat=True)
    )
    assert len(hashes) == 2
    assert verify_password(_SECOND_PASSWORD, str(hashes[0]))
    assert verify_password(_THIRD_PASSWORD, str(hashes[1]))


async def test_change_password_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(
        _PASSWORD_URL, json={"currentPassword": PASSWORD, "newPassword": _SECOND_PASSWORD}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    ("is_password_change_required", "reason"),
    [(False, None), (True, AuditReason.REQUIRED_CHANGE)],
)
async def test_change_password_valid_saves_credential_changed_log(
    client: AsyncClient, is_password_change_required: bool, reason: AuditReason | None
) -> None:
    account = await create_account(
        email="kim@kindoc.care", is_password_change_required=is_password_change_required
    )

    await _change_from_login(client, PASSWORD, _SECOND_PASSWORD)

    [log] = await AuditLog.filter(action=AuditAction.CREDENTIAL_CHANGED)
    assert (log.actor_account_id, log.actor_type) == (account.id, AuditActorType.ADMIN)
    assert (log.target_id, log.reason) == (str(account.id), reason)
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")


@pytest.mark.parametrize(
    ("current_password", "new_password", "reason"),
    [
        ("Wrong1234!", _SECOND_PASSWORD, AuditReason.WRONG_CREDENTIAL),
        (PASSWORD, PASSWORD, AuditReason.CREDENTIAL_REUSED),
    ],
)
async def test_change_password_failure_saves_credential_change_failed_log(
    client: AsyncClient, current_password: str, new_password: str, reason: AuditReason
) -> None:
    account = await create_account(email="kim@kindoc.care")
    access_token, _ = await _login(client)

    await _change(client, access_token, current_password, new_password)

    [log] = await AuditLog.filter(action=AuditAction.CREDENTIAL_CHANGE_FAILED)
    assert (log.actor_account_id, log.target_id, log.reason) == (
        account.id,
        str(account.id),
        reason,
    )


async def test_change_password_log_save_fails_keeps_old_password_and_tokens(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    # 기록 없이 비밀번호가 바뀌면 안 된다. 기록이 실패하면 비밀번호·이력·토큰도 되돌린다.
    account = await create_account(email="kim@kindoc.care", is_password_change_required=True)
    access_token, _ = await _login(client)
    logged_in = await Account.get(id=account.id)
    mocker.patch.object(AuditLogRepository, "create_audit_log", side_effect=RuntimeError("db down"))

    response = await _change(client, access_token, PASSWORD, _SECOND_PASSWORD)

    assert response.status_code == 500
    saved = await Account.get(id=account.id)
    assert saved.password_hash == PASSWORD_HASH
    assert saved.is_password_change_required is True
    assert saved.refresh_token_hash == logged_in.refresh_token_hash
    assert await PasswordHistory.all().count() == 0
