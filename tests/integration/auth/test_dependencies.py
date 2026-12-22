"""로그인 확인 의존성 통합 테스트 — 테스트 전용 경로에 붙여 HTTP 요청부터 DB 까지 본다.

아직 이 의존성을 쓰는 API 가 없어서 테스트에서만 경로를 붙인다.
"""

from datetime import UTC, datetime
from http.cookies import SimpleCookie
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient

from app.auth.dependencies import (
    get_current_account,
    get_current_account_before_password_change,
    get_current_admin,
)
from app.auth.router import REFRESH_COOKIE_NAME
from app.auth.schemas import CurrentAccount
from app.db.models import Account, AuditLog
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.logins import post_login

_ACCOUNT_URL = "/test-only/current-account"
_ADMIN_URL = "/test-only/current-admin"
_BEFORE_CHANGE_URL = "/test-only/current-account-before-password-change"


async def _current_account(
    account: Annotated[CurrentAccount, Depends(get_current_account)],
) -> CurrentAccount:
    return account


async def _current_account_before_password_change(
    account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
) -> CurrentAccount:
    return account


async def _current_admin(
    account: Annotated[CurrentAccount, Depends(get_current_admin)],
) -> CurrentAccount:
    return account


@pytest.fixture(autouse=True)
def _test_routes(app: FastAPI) -> None:
    # 세션에 하나뿐인 앱이라 처음 한 번만 붙인다.
    paths = {getattr(route, "path", None) for route in app.routes}
    if _ACCOUNT_URL not in paths:
        app.add_api_route(_ACCOUNT_URL, _current_account, methods=["GET"])
        app.add_api_route(_ADMIN_URL, _current_admin, methods=["GET"])
        app.add_api_route(
            _BEFORE_CHANGE_URL, _current_account_before_password_change, methods=["GET"]
        )


async def _login(client: AsyncClient, email: str = "kim@kindoc.care") -> tuple[str, str]:
    """로그인하고 액세스 토큰과 리프레시 토큰 쿠키 값을 돌려준다."""
    response = await post_login(client, json={"email": email, "password": PASSWORD})
    refresh_token = SimpleCookie(response.headers["set-cookie"])[REFRESH_COOKIE_NAME].value
    return response.json()["data"]["accessToken"], refresh_token


def _bearer(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def test_current_account_valid_token_returns_account_and_records_visit(
    client: AsyncClient,
) -> None:
    account = await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=(await create_checkup_center()).id,
    )
    access_token, _ = await _login(client)
    before = datetime.now(UTC)

    response = await client.get(
        _ACCOUNT_URL,
        headers=_bearer(access_token)
        | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": account.id,
        "userKey": account.user_key,
        "name": "홍길동",
        "accountRole": "USER",
        "centerId": account.center_id,
        "isAccountManager": False,
        "isPasswordChangeRequired": False,
        "isTotpRegistered": False,
        "isTotpSetupRequired": False,
    }
    saved = await Account.get(id=account.id)
    assert saved.last_visit_at is not None
    assert saved.last_visit_at >= before.replace(microsecond=0)
    assert (saved.last_visit_ip_address, saved.last_visit_user_agent) == (
        "198.51.100.9",
        "Chrome/1",
    )


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer not-a-jwt"}, {"Authorization": "Basic abc"}],
)
async def test_current_account_missing_or_bad_header_returns_401_unauthenticated(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.get(_ACCOUNT_URL, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_current_account_token_before_refresh_returns_401_unauthenticated(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")
    access_token, refresh_token = await _login(client)
    await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE_NAME}={refresh_token}"}
    )

    response = await client.get(_ACCOUNT_URL, headers=_bearer(access_token))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_current_account_stopped_account_returns_401_unauthenticated(
    client: AsyncClient,
) -> None:
    account = await create_account(email="kim@kindoc.care")
    access_token, _ = await _login(client)
    await Account.filter(id=account.id).update(is_active=False)

    response = await client.get(_ACCOUNT_URL, headers=_bearer(access_token))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_current_admin_hospital_account_returns_403_admin_required(
    client: AsyncClient,
) -> None:
    await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=(await create_checkup_center()).id,
    )
    access_token, _ = await _login(client)

    response = await client.get(_ADMIN_URL, headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_current_admin_admin_account_returns_account(client: AsyncClient) -> None:
    await create_account(email="kim@kindoc.care", account_role=AccountRole.ADMIN)
    access_token, _ = await _login(client)

    response = await client.get(_ADMIN_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["accountRole"] == "ADMIN"


async def test_current_admin_ended_session_returns_401_before_admin_check(
    client: AsyncClient,
) -> None:
    # 끝난 로그인의 토큰이면 관리자 여부를 보기 전에 401 이다.
    account = await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=(await create_checkup_center()).id,
    )
    access_token, _ = await _login(client)
    await Account.filter(id=account.id).update(refresh_token_hash="")

    response = await client.get(_ADMIN_URL, headers=_bearer(access_token))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize("url", [_ACCOUNT_URL, _ADMIN_URL])
@pytest.mark.parametrize("account_role", [AccountRole.ADMIN, AccountRole.USER])
async def test_current_account_change_required_returns_403_without_log(
    client: AsyncClient, url: str, account_role: AccountRole
) -> None:
    # 병원 담당자가 관리자 API 를 불러도 비밀번호 변경 필요가 먼저다.
    await create_account(
        email="kim@kindoc.care",
        account_role=account_role,
        center_id=None if account_role == AccountRole.ADMIN else (await create_checkup_center()).id,
        is_password_change_required=True,
    )
    access_token, _ = await _login(client)
    logs_before = await AuditLog.all().count()

    response = await client.get(url, headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    assert await AuditLog.all().count() == logs_before


async def test_current_account_before_password_change_change_required_returns_account(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care", is_password_change_required=True)
    access_token, _ = await _login(client)

    response = await client.get(_BEFORE_CHANGE_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["isPasswordChangeRequired"] is True


async def test_current_account_before_password_change_without_token_returns_401(
    client: AsyncClient,
) -> None:
    response = await client.get(_BEFORE_CHANGE_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
