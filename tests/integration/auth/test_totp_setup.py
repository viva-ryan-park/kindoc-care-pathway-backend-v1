"""2차 인증 등록 통합 테스트 — 등록 전 막기, 등록 준비·확정, 로그인·내 정보의 등록 필요 여부."""

from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import parse_qs, unquote, urlparse

import pyotp
import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient

from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.db.models import Account, AuditLog
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.lib.encryption import decrypt_text
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.logins import post_login
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

_ACCOUNT_URL = "/test-only/totp-current-account"
_LOGIN_URL = "/api/v1/auth/login"
_ME_URL = "/api/v1/accounts/me"
_SETUP_URL = "/api/v1/auth/totp/setup"
_CONFIRM_URL = "/api/v1/auth/totp/confirm"
_EMAIL = "kim@kindoc.care"
_NEW_PASSWORD = "Second2@pass"  # pragma: allowlist secret (테스트 전용 값)


async def _current_account(
    account: Annotated[CurrentAccount, Depends(get_current_account)],
) -> CurrentAccount:
    return account


@pytest.fixture(autouse=True)
def _test_routes(app: FastAPI) -> None:
    # 세션에 하나뿐인 앱이라 처음 한 번만 붙인다.
    paths = {getattr(route, "path", None) for route in app.routes}
    if _ACCOUNT_URL not in paths:
        app.add_api_route(_ACCOUNT_URL, _current_account, methods=["GET"])


async def _login(client: AsyncClient) -> dict[str, str]:
    """로그인하고 Authorization 헤더를 돌려준다."""
    response = await post_login(client, json={"email": _EMAIL, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _unregistered_admin() -> Account:
    return await create_account(email=_EMAIL, is_totp_registered=False)


async def _hospital_user() -> Account:
    center = await create_checkup_center()
    return await create_account(email=_EMAIL, account_role=AccountRole.USER, center_id=center.id)


async def _setup(client: AsyncClient, headers: dict[str, str]) -> str:
    """등록 준비를 부르고 받은 비밀값을 돌려준다."""
    response = await client.post(_SETUP_URL, headers=headers)
    secret: str = response.json()["data"]["secret"]
    return secret


async def test_login_unregistered_admin_returns_setup_required(client: AsyncClient) -> None:
    await _unregistered_admin()

    response = await client.post(_LOGIN_URL, json={"email": _EMAIL, "password": PASSWORD})

    assert response.status_code == 200
    assert response.json()["data"]["isTotpSetupRequired"] is True


async def test_login_unregistered_hospital_user_returns_not_required(client: AsyncClient) -> None:
    # 병원 담당자는 2차 인증이 선택이다.
    await _hospital_user()

    response = await client.post(_LOGIN_URL, json={"email": _EMAIL, "password": PASSWORD})

    assert response.status_code == 200
    assert response.json()["data"]["isTotpSetupRequired"] is False


async def test_current_account_unregistered_admin_returns_403_without_log(
    client: AsyncClient,
) -> None:
    await _unregistered_admin()
    headers = await _login(client)
    logs_before = await AuditLog.all().count()

    response = await client.get(_ACCOUNT_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "TOTP_SETUP_REQUIRED"
    assert await AuditLog.all().count() == logs_before


async def test_current_account_unregistered_hospital_user_returns_account(
    client: AsyncClient,
) -> None:
    await _hospital_user()
    headers = await _login(client)

    response = await client.get(_ACCOUNT_URL, headers=headers)

    assert response.status_code == 200
    assert (response.json()["isTotpRegistered"], response.json()["isTotpSetupRequired"]) == (
        False,
        False,
    )


async def test_current_account_change_and_setup_required_returns_password_first(
    client: AsyncClient,
) -> None:
    # 비밀번호 변경이 2차 인증 등록보다 먼저다.
    await create_account(email=_EMAIL, is_password_change_required=True, is_totp_registered=False)
    headers = await _login(client)

    response = await client.get(_ACCOUNT_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"


async def test_me_and_logout_unregistered_admin_succeed(client: AsyncClient) -> None:
    await _unregistered_admin()
    headers = await _login(client)

    me = await client.get(_ME_URL, headers=headers)
    logout = await client.post("/api/v1/auth/logout", headers=headers)

    assert me.status_code == 200
    assert (me.json()["data"]["isTotpRegistered"], me.json()["data"]["isTotpSetupRequired"]) == (
        False,
        True,
    )
    assert logout.status_code == 200


async def test_setup_change_required_returns_403(client: AsyncClient) -> None:
    await create_account(email=_EMAIL, is_password_change_required=True, is_totp_registered=False)
    headers = await _login(client)

    response = await client.post(_SETUP_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"


async def test_change_password_unregistered_admin_returns_setup_required(
    client: AsyncClient,
) -> None:
    await create_account(email=_EMAIL, is_password_change_required=True, is_totp_registered=False)
    headers = await _login(client)

    response = await client.post(
        "/api/v1/auth/password",
        headers=headers,
        json={"currentPassword": PASSWORD, "newPassword": _NEW_PASSWORD},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["isPasswordChangeRequired"], data["isTotpSetupRequired"]) == (False, True)


async def test_setup_unregistered_admin_returns_secret_and_uri_without_saving(
    client: AsyncClient,
) -> None:
    account = await _unregistered_admin()
    headers = await _login(client)

    response = await client.post(_SETUP_URL, headers=headers)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert set(data) == {"secret", "otpauthUri"}
    assert len(data["secret"]) == 32
    uri = urlparse(data["otpauthUri"])
    assert (uri.scheme, uri.netloc) == ("otpauth", "totp")
    assert unquote(uri.path) == f"/Kindoc Care Pathway:{_EMAIL}"
    query = parse_qs(uri.query)
    assert (query["secret"], query["issuer"]) == ([data["secret"]], ["Kindoc Care Pathway"])
    saved = await Account.get(id=account.id)
    assert (saved.totp_secret_encrypted, saved.totp_registered_at) == (None, None)


async def test_confirm_valid_code_registers_and_unblocks(client: AsyncClient) -> None:
    account = await _unregistered_admin()
    headers = await _login(client)
    secret = await _setup(client, headers)
    before = datetime.now(UTC)

    response = await client.post(
        _CONFIRM_URL, headers=headers, json={"secret": secret, "code": pyotp.TOTP(secret).now()}
    )

    assert response.status_code == 200, response.text
    saved = await Account.get(id=account.id)
    assert saved.totp_secret_encrypted is not None
    assert saved.totp_secret_encrypted != secret
    assert decrypt_text(saved.totp_secret_encrypted, TEST_TOTP_ENCRYPTION_KEY) == secret
    assert saved.totp_registered_at is not None
    assert saved.totp_registered_at >= before.replace(microsecond=0)
    # 등록 확인에 쓴 번호로 바로 로그인하지 못하게 그 시간 구간을 남긴다.
    assert saved.totp_last_used_step == pyotp.TOTP(secret).timecode(datetime.now(UTC))
    log = await AuditLog.get(action=AuditAction.TOTP_REGISTERED)
    assert (log.actor_account_id, log.target_type, log.target_id) == (
        account.id,
        AuditTargetType.ACCOUNT,
        str(account.id),
    )
    assert (log.before_value, log.after_value) == (None, None)
    assert (await client.get(_ACCOUNT_URL, headers=headers)).status_code == 200


async def test_confirm_hospital_user_registers(client: AsyncClient) -> None:
    # 병원 담당자도 원하면 같은 API 로 등록한다.
    account = await _hospital_user()
    headers = await _login(client)
    secret = await _setup(client, headers)

    response = await client.post(
        _CONFIRM_URL, headers=headers, json={"secret": secret, "code": pyotp.TOTP(secret).now()}
    )

    assert response.status_code == 200
    assert (await Account.get(id=account.id)).totp_registered_at is not None


async def test_confirm_wrong_code_returns_422_without_saving(client: AsyncClient) -> None:
    account = await _unregistered_admin()
    headers = await _login(client)
    secret = await _setup(client, headers)
    wrong_code = f"{(int(pyotp.TOTP(secret).now()) + 500_000) % 1_000_000:06d}"

    response = await client.post(
        _CONFIRM_URL, headers=headers, json={"secret": secret, "code": wrong_code}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TOTP_CONFIRM_FAILED"
    assert (await Account.get(id=account.id)).totp_registered_at is None
    assert not await AuditLog.filter(action=AuditAction.TOTP_REGISTERED).exists()


@pytest.mark.parametrize(
    "body",
    [
        {"secret": "abc", "code": "123456"},
        {"secret": "A" * 32, "code": "12345"},
        {"secret": "A" * 32, "code": "12345a"},
        {"secret": "A" * 32},
    ],
)
async def test_confirm_malformed_body_returns_400(
    client: AsyncClient, body: dict[str, str]
) -> None:
    await _unregistered_admin()
    headers = await _login(client)

    response = await client.post(_CONFIRM_URL, headers=headers, json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("url", [_SETUP_URL, _CONFIRM_URL])
async def test_totp_setup_registered_account_returns_409(client: AsyncClient, url: str) -> None:
    # 다시 등록하려면 다른 관리자가 재설정해야 한다.
    await create_account(email=_EMAIL)
    headers = await _login(client)

    response = await client.post(url, headers=headers, json={"secret": "A" * 32, "code": "123456"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TOTP_ALREADY_REGISTERED"


@pytest.mark.parametrize("url", [_SETUP_URL, _CONFIRM_URL])
async def test_totp_setup_without_token_returns_401(client: AsyncClient, url: str) -> None:
    response = await client.post(url, json={"secret": "A" * 32, "code": "123456"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
