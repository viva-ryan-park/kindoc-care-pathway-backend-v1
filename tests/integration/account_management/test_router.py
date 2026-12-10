"""계정 관리 API 통합 테스트 — 실제 MySQL(testcontainers)에 HTTP 로 호출한다 (SI-03)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
from httpx import AsyncClient, Response

from app.db.models import Account, LoginLock
from app.enums.accounts import AccountStatus, AccountType
from app.enums.auth_sessions import LoginLockScope
from tests.factories.accounts import PASSWORD, create_account

_LOGIN_URL = "/api/v1/auth/login"
_TOTP_SETUP_URL = "/api/v1/auth/totp/setup"
_TOTP_CONFIRM_URL = "/api/v1/auth/totp/confirm"
_ACCOUNTS_URL = "/api/v1/accounts"


def _data(body: dict[str, Any]) -> Any:
    assert body["success"] is True
    return body["data"]


def _error_code(response: Response) -> str:
    body = response.json()
    assert body["success"] is False
    code: str = body["error"]["code"]
    return code


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    login = await client.post(_LOGIN_URL, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {_data(login.json())['access_token']}"}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    """2차 인증까지 등록한 관리자로 로그인한다."""
    headers = await _headers(client, await create_account(account_type=AccountType.ADMIN))
    secret = _data((await client.post(_TOTP_SETUP_URL, headers=headers)).json())["secret"]
    await client.post(
        _TOTP_CONFIRM_URL,
        headers=headers,
        json={"secret": secret, "code": pyotp.TOTP(secret).now()},
    )
    return headers


async def test_list_accounts_admin_gets_page_with_lock_and_inactive_state(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    locked = await create_account(email="locked@example.com")
    await LoginLock.create(
        email=locked.email,
        scope=LoginLockScope.EMAIL,
        ip_address=None,
        locked_until=datetime.now(UTC) + timedelta(minutes=10),
    )
    long_ago = datetime.now(UTC) - timedelta(days=91)
    inactive = await create_account(email="inactive@example.com")
    await Account.filter(id=inactive.id).update(created_at=long_ago, last_login_at=long_ago)

    response = await client.get(_ACCOUNTS_URL, headers=headers)

    assert response.status_code == 200
    data = _data(response.json())
    assert data["page_data"]["total"] == 3
    items = {item["email"]: item for item in data["items"]}
    assert (
        items["locked@example.com"]["is_locked"],
        items["locked@example.com"]["is_inactive"],
    ) == (
        True,
        False,
    )
    assert (
        items["inactive@example.com"]["is_locked"],
        items["inactive@example.com"]["is_inactive"],
    ) == (False, True)
    assert items["inactive@example.com"]["last_login_at"].endswith("+09:00")
    assert "password_hash" not in items["locked@example.com"]
    assert "totp_secret_encrypted" not in items["locked@example.com"]


async def test_list_accounts_filters_by_query(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_account(email="kim@example.com", center_id=7)
    await create_account(email="lee@example.com", center_id=8, status=AccountStatus.STOPPED)

    by_keyword = await client.get(_ACCOUNTS_URL, headers=headers, params={"keyword": "kim@"})
    by_center = await client.get(_ACCOUNTS_URL, headers=headers, params={"center_id": 8})
    by_status = await client.get(_ACCOUNTS_URL, headers=headers, params={"status": "STOPPED"})
    too_short = await client.get(_ACCOUNTS_URL, headers=headers, params={"keyword": "k"})

    assert [item["email"] for item in _data(by_keyword.json())["items"]] == ["kim@example.com"]
    assert [item["email"] for item in _data(by_center.json())["items"]] == ["lee@example.com"]
    assert [item["email"] for item in _data(by_status.json())["items"]] == ["lee@example.com"]
    assert (too_short.status_code, _error_code(too_short)) == (400, "VALIDATION_ERROR")


async def test_get_account_admin_gets_account_or_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    account = await create_account(email="kim@example.com")

    found = await client.get(f"{_ACCOUNTS_URL}/{account.id}", headers=headers)
    missing = await client.get(f"{_ACCOUNTS_URL}/999999", headers=headers)

    assert found.status_code == 200
    assert _data(found.json())["email"] == "kim@example.com"
    assert (missing.status_code, _error_code(missing)) == (404, "ACCOUNT_NOT_FOUND")


async def test_account_management_user_gets_forbidden(client: AsyncClient) -> None:
    user = await create_account(email="user@example.com")
    headers = await _headers(client, user)

    listed = await client.get(_ACCOUNTS_URL, headers=headers)
    one = await client.get(f"{_ACCOUNTS_URL}/{user.id}", headers=headers)

    assert (listed.status_code, _error_code(listed)) == (403, "FORBIDDEN")
    assert (one.status_code, _error_code(one)) == (403, "FORBIDDEN")


async def test_account_management_without_login_returns_401(client: AsyncClient) -> None:
    response = await client.get(_ACCOUNTS_URL)

    assert (response.status_code, _error_code(response)) == (401, "UNAUTHENTICATED")


async def test_account_management_admin_without_totp_must_register_first(
    client: AsyncClient,
) -> None:
    headers = await _headers(client, await create_account(account_type=AccountType.ADMIN))

    response = await client.get(_ACCOUNTS_URL, headers=headers)

    assert (response.status_code, _error_code(response)) == (403, "TOTP_SETUP_REQUIRED")
