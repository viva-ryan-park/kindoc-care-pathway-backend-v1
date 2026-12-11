"""AuthService 단위 테스트 — 계정 서비스를 mock 으로 바꿔 토큰 발급과 로그인 기록만 본다."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.accounts.exceptions import LoginFailedError
from app.accounts.schemas import LoginAccount
from app.accounts.service import AccountService
from app.auth.exceptions import DuplicateSessionError
from app.auth.schemas import ClientInfo, LoginRequest
from app.auth.service import AuthService
from app.core.config import Settings
from app.enums.accounts import AccountType
from app.lib.tokens import decode_access_token, decode_refresh_token, hash_token
from tests.factories.accounts import PASSWORD

_JWT_SECRET = "unit-test-only-jwt-secret-for-auth-service-" + "0" * 30  # pragma: allowlist secret
_USER_KEY = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f"
_CLIENT = ClientInfo(ip_address="203.0.113.7", user_agent="Mozilla/5.0")


@pytest.fixture
def account_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccountService, instance=True)
    mock.verify_login.return_value = LoginAccount(
        id=5,
        user_key=_USER_KEY,
        name="김담당",
        account_type=AccountType.USER,
        has_active_session=False,
    )
    return mock


@pytest.fixture
def service(account_service: AsyncMock) -> AuthService:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_JWT_SECRET),
        login_token_seconds=3600,
    )
    return AuthService(account_service, settings)


def _request(*, is_force: bool = False) -> LoginRequest:
    return LoginRequest(email="kim@kindoc.care", password=PASSWORD, is_force=is_force)


def _with_active_session(account_service: AsyncMock) -> None:
    account = account_service.verify_login.return_value
    account_service.verify_login.return_value = account.model_copy(
        update={"has_active_session": True}
    )


async def test_login_valid_credentials_issues_tokens_for_account(
    service: AuthService, account_service: AsyncMock
) -> None:
    result = await service.login(_request(), _CLIENT)

    account_service.verify_login.assert_awaited_once_with("kim@kindoc.care", PASSWORD)
    refresh = decode_refresh_token(result.refresh_token, _JWT_SECRET)
    access = decode_access_token(result.response.access_token, _JWT_SECRET)
    assert (refresh.user_key, access.user_key) == (_USER_KEY, _USER_KEY)
    # 액세스 토큰에는 리프레시 토큰의 해시가 들어 있다.
    assert access.refresh_token_hash == hash_token(result.refresh_token)


async def test_login_valid_credentials_expires_both_tokens_after_login_seconds(
    service: AuthService, account_service: AsyncMock
) -> None:
    result = await service.login(_request(), _CLIENT)

    visited_at = account_service.record_login.await_args.kwargs["visited_at"]
    expires_at = visited_at + timedelta(seconds=3600)
    assert decode_access_token(result.response.access_token, _JWT_SECRET).expires_at == expires_at
    assert decode_refresh_token(result.refresh_token, _JWT_SECRET).expires_at == expires_at
    assert account_service.record_login.await_args.kwargs["refresh_token_expires_at"] == expires_at
    assert result.response.access_token_expires_at == expires_at
    assert result.response.refresh_token_expires_at == expires_at
    assert result.refresh_cookie_max_age == 3600


async def test_login_valid_credentials_records_refresh_token_hash_and_client(
    service: AuthService, account_service: AsyncMock
) -> None:
    result = await service.login(_request(), _CLIENT)

    account_service.record_login.assert_awaited_once()
    args = account_service.record_login.await_args
    assert args.args == (5,)
    assert args.kwargs["refresh_token_hash"] == hash_token(result.refresh_token)
    assert (args.kwargs["ip_address"], args.kwargs["user_agent"]) == ("203.0.113.7", "Mozilla/5.0")


async def test_login_valid_credentials_returns_name_and_account_type(
    service: AuthService,
) -> None:
    result = await service.login(_request(), _CLIENT)

    assert (result.response.name, result.response.account_type) == ("김담당", AccountType.USER)


async def test_login_failed_verification_does_not_record_login(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.verify_login.side_effect = LoginFailedError()

    with pytest.raises(LoginFailedError):
        await service.login(_request(), _CLIENT)

    account_service.record_login.assert_not_awaited()


async def test_login_active_session_without_force_raises_duplicate_session(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_active_session(account_service)

    with pytest.raises(DuplicateSessionError):
        await service.login(_request(), _CLIENT)

    account_service.record_login.assert_not_awaited()


async def test_login_active_session_with_force_issues_new_tokens(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_active_session(account_service)

    result = await service.login(_request(is_force=True), _CLIENT)

    args = account_service.record_login.await_args
    assert args.kwargs["refresh_token_hash"] == hash_token(result.refresh_token)
