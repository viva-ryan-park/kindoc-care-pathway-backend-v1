"""AuthSessionService 단위 테스트 — repository 와 계정 service 를 mock 으로 바꿔 규칙만 본다."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.accounts.schemas import AccountResponse
from app.accounts.service import AccountService
from app.auth_sessions.exceptions import (
    AccountStoppedError,
    LoginFailedError,
    SessionExpiredError,
    UnauthenticatedError,
)
from app.auth_sessions.repository import AuthSessionRepository
from app.auth_sessions.schemas import ClientInfo, CurrentAccount, LoginRequest
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings
from app.enums.accounts import AccountStatus, AccountType
from app.enums.auth_sessions import SessionRevokeReason
from app.lib.tokens import decode_access_token, hash_token
from tests.factories.accounts import PASSWORD, build_account
from tests.factories.auth_sessions import build_auth_session

_SECRET = "unit-test-only-jwt-secret-0123456789abcdef"  # pragma: allowlist secret
_CLIENT = ClientInfo(ip_address="10.0.0.1", user_agent="test-agent")


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_SECRET),
        access_token_minutes=60,
        session_hours=3,
    )


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuthSessionRepository, instance=True)
    return mock


@pytest.fixture
def account_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccountService, instance=True)
    return mock


@pytest.fixture
def service(
    repository: AsyncMock, account_service: AsyncMock, settings: Settings
) -> AuthSessionService:
    return AuthSessionService(repository, account_service, settings)


def _account_response(status: AccountStatus = AccountStatus.ACTIVE) -> AccountResponse:
    account = build_account(id=7, center_id=11)
    account.status = status
    return AccountResponse.model_validate(account)


async def test_login_valid_credentials_issues_tokens_and_records_login(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    repository.create_auth_session.return_value = build_auth_session(build_account(id=7), id=3)

    tokens = await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    data = repository.create_auth_session.await_args.args[0]
    assert data.account_id == 7
    assert data.refresh_token_hash == hash_token(tokens.refresh_token)
    assert data.ip_address == "10.0.0.1"
    claims = decode_access_token(tokens.response.access_token, _SECRET)
    assert (claims.account_id, claims.session_id, claims.center_id) == (7, 3, 11)
    assert claims.expires_at - claims.issued_at == timedelta(minutes=60)
    account_service.record_login.assert_awaited_once()


async def test_login_wrong_credentials_raises_login_failed(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = None

    with pytest.raises(LoginFailedError):
        await service.login(LoginRequest(email="user@example.com", password="x"), _CLIENT)

    repository.create_auth_session.assert_not_awaited()


async def test_login_stopped_account_raises_account_stopped(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response(AccountStatus.STOPPED)

    with pytest.raises(AccountStoppedError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    repository.create_auth_session.assert_not_awaited()


async def test_refresh_valid_token_rotates_and_keeps_session_expiry(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    session = build_auth_session(build_account(id=7), id=3, refresh_token="old")
    repository.get_auth_session_by_refresh_token_hash.return_value = session
    repository.update_refresh_token_hash.return_value = True
    account_service.get_account.return_value = _account_response()

    tokens = await service.refresh("old")

    repository.update_refresh_token_hash.assert_awaited_once_with(
        3, hash_token("old"), hash_token(tokens.refresh_token)
    )
    assert tokens.refresh_token != "old"
    assert tokens.response.session_expires_at == session.expires_at
    assert 0 < tokens.refresh_cookie_max_age <= 3 * 60 * 60


async def test_refresh_without_cookie_raises_session_expired(service: AuthSessionService) -> None:
    with pytest.raises(SessionExpiredError):
        await service.refresh(None)


async def test_refresh_previous_token_reused_revokes_session(
    service: AuthSessionService, repository: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = None
    repository.get_auth_session_by_previous_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7), id=3
    )

    with pytest.raises(SessionExpiredError):
        await service.refresh("stolen")

    repository.update_revoked.assert_awaited_once()
    assert repository.update_revoked.await_args.args[2] == SessionRevokeReason.REUSE_DETECTED


@pytest.mark.parametrize(
    ("expires_at", "revoked_at"),
    [
        (datetime.now(UTC) - timedelta(seconds=1), None),
        (None, datetime.now(UTC)),
    ],
)
async def test_refresh_ended_session_raises_session_expired(
    service: AuthSessionService,
    repository: AsyncMock,
    expires_at: datetime | None,
    revoked_at: datetime | None,
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7), expires_at=expires_at, revoked_at=revoked_at
    )

    with pytest.raises(SessionExpiredError):
        await service.refresh("token")

    repository.update_refresh_token_hash.assert_not_awaited()


async def test_refresh_stopped_account_raises_account_stopped(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    account_service.get_account.return_value = _account_response(AccountStatus.STOPPED)

    with pytest.raises(AccountStoppedError):
        await service.refresh("token")


async def test_refresh_concurrent_update_lost_raises_session_expired(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    account_service.get_account.return_value = _account_response()
    repository.update_refresh_token_hash.return_value = False

    with pytest.raises(SessionExpiredError):
        await service.refresh("token")


async def test_authenticate_valid_token_returns_account_from_db(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    account = build_account(id=7, account_type=AccountType.USER, center_id=11)
    repository.create_auth_session.return_value = build_auth_session(account, id=3)
    tokens = await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)
    repository.get_auth_session_with_account.return_value = build_auth_session(account, id=3)

    current = await service.authenticate(tokens.response.access_token)

    assert current == CurrentAccount(
        account_id=7, session_id=3, account_type=AccountType.USER, center_id=11
    )


@pytest.mark.parametrize("token", [None, "", "not-a-jwt"])
async def test_authenticate_missing_or_malformed_token_raises_unauthenticated(
    service: AuthSessionService, token: str | None
) -> None:
    with pytest.raises(UnauthenticatedError):
        await service.authenticate(token)


@pytest.mark.parametrize("case", ["revoked", "other_account", "stopped", "missing"])
async def test_authenticate_unusable_session_raises_unauthenticated(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock, case: str
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    account = build_account(id=7)
    repository.create_auth_session.return_value = build_auth_session(account, id=3)
    tokens = await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)
    session = build_auth_session(account, id=3)
    if case == "revoked":
        session.revoked_at = datetime.now(UTC)
    elif case == "other_account":
        session = build_auth_session(build_account(id=8), id=3)
    elif case == "stopped":
        account.status = AccountStatus.STOPPED
    repository.get_auth_session_with_account.return_value = None if case == "missing" else session

    with pytest.raises(UnauthenticatedError):
        await service.authenticate(tokens.response.access_token)


async def test_logout_revokes_current_session(
    service: AuthSessionService, repository: AsyncMock
) -> None:
    current = CurrentAccount(account_id=7, session_id=3, account_type=AccountType.USER, center_id=1)

    await service.logout(current)

    repository.update_revoked.assert_awaited_once()
    assert repository.update_revoked.await_args.args[0] == 3
    assert repository.update_revoked.await_args.args[2] == SessionRevokeReason.LOGOUT
