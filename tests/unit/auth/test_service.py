"""AuthService 단위 테스트 — 계정 서비스를 mock 으로 바꿔 토큰 발급과 로그인 기록만 본다."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.accounts.exceptions import AccountStoppedError, LoginFailedError
from app.accounts.schemas import LoginAccount, SessionAccount
from app.accounts.service import AccountService
from app.auth.exceptions import (
    DuplicateSessionError,
    SessionExpiredError,
    SessionReplacedError,
    SessionTokenInvalidError,
)
from app.auth.schemas import ClientInfo, LoginRequest
from app.auth.service import AuthService
from app.core.config import Settings
from app.enums.accounts import AccountType
from app.lib.tokens import (
    decode_access_token,
    decode_refresh_token,
    encode_refresh_token,
    hash_token,
)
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
        refreshed_access_token_seconds=10800,
        refreshed_refresh_token_seconds=7200,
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


def _refresh_token(*, expires_in: timedelta = timedelta(hours=1), secret: str = _JWT_SECRET) -> str:
    return encode_refresh_token(
        user_key=_USER_KEY, expires_at=datetime.now(UTC) + expires_in, secret=secret
    )


def _with_session_account(
    account_service: AsyncMock, refresh_token_hash: str, *, is_active: bool = True
) -> None:
    account_service.get_session_account.return_value = SessionAccount(
        id=5, user_key=_USER_KEY, is_active=is_active, refresh_token_hash=refresh_token_hash
    )
    account_service.replace_refresh_token.return_value = True


async def test_refresh_valid_token_issues_tokens_with_refreshed_seconds(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))

    result = await service.refresh(current)

    access = decode_access_token(result.response.access_token, _JWT_SECRET)
    refresh = decode_refresh_token(result.refresh_token, _JWT_SECRET)
    assert refresh.expires_at - access.expires_at == timedelta(seconds=7200 - 10800)
    assert result.response.access_token_expires_at == access.expires_at
    assert result.response.refresh_token_expires_at == refresh.expires_at
    assert result.refresh_cookie_max_age == 7200
    # 새 액세스 토큰에는 새 리프레시 토큰의 해시가 들어 있다.
    assert access.refresh_token_hash == hash_token(result.refresh_token)


async def test_refresh_valid_token_replaces_only_if_current_hash_unchanged(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))

    result = await service.refresh(current)

    account_service.get_session_account.assert_awaited_once_with(_USER_KEY)
    account_service.replace_refresh_token.assert_awaited_once_with(
        5,
        current_hash=hash_token(current),
        new_hash=hash_token(result.refresh_token),
        new_expires_at=result.response.refresh_token_expires_at,
    )
    account_service.record_login.assert_not_awaited()


@pytest.mark.parametrize("refresh_token", [None, ""])
async def test_refresh_no_cookie_raises_session_expired(
    service: AuthService, refresh_token: str | None
) -> None:
    with pytest.raises(SessionExpiredError):
        await service.refresh(refresh_token)


async def test_refresh_expired_token_raises_session_expired(service: AuthService) -> None:
    with pytest.raises(SessionExpiredError):
        await service.refresh(_refresh_token(expires_in=timedelta(seconds=-1)))


@pytest.mark.parametrize(
    "refresh_token",
    ["not-a-jwt", _refresh_token(secret="other-secret-" + "0" * 60)],  # pragma: allowlist secret
)
async def test_refresh_invalid_token_raises_invalid_token(
    service: AuthService, refresh_token: str
) -> None:
    with pytest.raises(SessionTokenInvalidError):
        await service.refresh(refresh_token)


async def test_refresh_unknown_account_raises_invalid_token(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = None

    with pytest.raises(SessionTokenInvalidError):
        await service.refresh(_refresh_token())


async def test_refresh_logged_out_account_raises_session_expired(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_session_account(account_service, "")

    with pytest.raises(SessionExpiredError):
        await service.refresh(_refresh_token())


async def test_refresh_other_stored_hash_raises_session_replaced(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_session_account(account_service, "a" * 64)

    with pytest.raises(SessionReplacedError):
        await service.refresh(_refresh_token())

    account_service.replace_refresh_token.assert_not_awaited()


async def test_refresh_stopped_account_raises_account_stopped(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current), is_active=False)
    account_service.ensure_active.side_effect = AccountStoppedError()

    with pytest.raises(AccountStoppedError):
        await service.refresh(current)

    account_service.replace_refresh_token.assert_not_awaited()


async def test_refresh_hash_changed_before_saving_raises_session_replaced(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))
    account_service.replace_refresh_token.return_value = False

    with pytest.raises(SessionReplacedError):
        await service.refresh(current)
