"""AuthSessionService 단위 테스트 — repository 와 계정 service 를 mock 으로 바꿔 규칙만 본다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.accounts.schemas import AccountResponse
from app.accounts.service import AccountService
from app.audit_logs.service import AuditLogService
from app.auth_sessions.exceptions import (
    AccountStoppedError,
    DuplicateSessionError,
    LoginFailedError,
    LoginLockedError,
    SessionExpiredError,
    SessionReplacedError,
    UnauthenticatedError,
)
from app.auth_sessions.repository import AuthSessionRepository
from app.auth_sessions.schemas import ClientInfo, CurrentAccount, LoginRequest
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings
from app.db.models import LoginLock
from app.enums.accounts import AccountStatus, AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.enums.auth_sessions import LoginLockScope, SessionRevokeReason
from app.lib.tokens import decode_access_token, hash_token
from tests.factories.accounts import PASSWORD, build_account
from tests.factories.auth_sessions import build_auth_session

_SECRET = "unit-test-only-jwt-secret-0123456789abcdef"  # pragma: allowlist secret
_TOTP_KEY = "NOrn7lELhmlpO_dt3jvaWPoR4aG1RxdGjnc9LdaZTAs="  # pragma: allowlist secret
_CLIENT = ClientInfo(ip_address="10.0.0.1", user_agent="test-agent")


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_SECRET),
        totp_encryption_key=SecretStr(_TOTP_KEY),
        access_token_minutes=60,
        session_hours=3,
    )


@asynccontextmanager
async def _no_transaction() -> AsyncIterator[None]:
    yield


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # 단위 테스트에는 DB 가 없으므로 트랜잭션을 아무 일도 하지 않는 것으로 바꾼다.
    mocker.patch("app.auth_sessions.service.in_transaction", _no_transaction)
    mock: AsyncMock = mocker.create_autospec(AuthSessionRepository, instance=True)
    # 기본은 잠금·지난 실패·로그인된 곳이 모두 없는 상태
    mock.get_active_login_lock.return_value = None
    mock.count_login_failures.return_value = 0
    mock.exists_active_auth_session.return_value = False
    return mock


@pytest.fixture
def account_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccountService, instance=True)
    mock.get_account_id_by_email.return_value = None
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture
def service(
    repository: AsyncMock, account_service: AsyncMock, audit_service: AsyncMock, settings: Settings
) -> AuthSessionService:
    return AuthSessionService(repository, account_service, audit_service, settings)


def _recorded(audit_service: AsyncMock) -> list[tuple[AuditEvent, AuditReason | None]]:
    return [
        (call.args[0].event, call.args[0].reason) for call in audit_service.record.await_args_list
    ]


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
    account_service.lock_account.assert_awaited_once_with(7)
    account_service.record_login.assert_awaited_once()
    repository.update_revoked_for_account.assert_not_awaited()


async def test_login_existing_session_raises_duplicate_session(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    repository.exists_active_auth_session.return_value = True

    with pytest.raises(DuplicateSessionError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    repository.update_revoked_for_account.assert_not_awaited()
    repository.create_auth_session.assert_not_awaited()


async def test_login_existing_session_confirmed_ends_previous_and_issues_tokens(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    repository.exists_active_auth_session.return_value = True
    repository.create_auth_session.return_value = build_auth_session(build_account(id=7), id=4)

    await service.login(
        LoginRequest(email="user@example.com", password=PASSWORD, end_previous_session=True),
        _CLIENT,
    )

    repository.update_revoked_for_account.assert_awaited_once()
    args = repository.update_revoked_for_account.await_args.args
    assert (args[0], args[2]) == (7, SessionRevokeReason.NEW_LOGIN)
    repository.create_auth_session.assert_awaited_once()


async def test_login_wrong_credentials_raises_login_failed(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = None

    with pytest.raises(LoginFailedError):
        await service.login(LoginRequest(email="user@example.com", password="x"), _CLIENT)

    # 비밀번호가 틀리면 로그인된 곳이 있는지 보지 않는다 (DUPLICATE_SESSION 으로 새지 않게)
    repository.exists_active_auth_session.assert_not_awaited()
    repository.create_auth_session.assert_not_awaited()


async def test_login_locked_raises_login_locked_without_checking_password(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    locked_until = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)
    repository.get_active_login_lock.return_value = _login_lock(locked_until)

    with pytest.raises(LoginLockedError) as error:
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    assert error.value.details == [{"locked_until": "2026-12-10T10:00:00+09:00"}]
    account_service.verify_credentials.assert_not_awaited()
    repository.create_login_failure.assert_not_awaited()


async def test_login_wrong_password_below_limit_records_failure_only(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = None
    account_service.get_account_id_by_email.return_value = 7
    repository.count_login_failures.return_value = 4

    with pytest.raises(LoginFailedError):
        await service.login(LoginRequest(email="user@example.com", password="x"), _CLIENT)

    data = repository.create_login_failure.await_args.args[0]
    assert (data.email, data.account_id, data.ip_address) == ("user@example.com", 7, "10.0.0.1")
    repository.create_login_lock.assert_not_awaited()
    repository.delete_login_failures.assert_not_awaited()


@pytest.mark.parametrize(
    ("email_failure_count", "ip_failure_count", "scope", "ip_address", "lock_minutes"),
    [
        (5, 5, LoginLockScope.EMAIL_AND_IP, "10.0.0.1", 10),
        (10, 5, LoginLockScope.EMAIL, None, 30),
    ],
)
async def test_login_failure_reaching_limit_locks_and_raises_login_locked(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    email_failure_count: int,
    ip_failure_count: int,
    scope: LoginLockScope,
    ip_address: str | None,
    lock_minutes: int,
) -> None:
    account_service.verify_credentials.return_value = None
    repository.count_login_failures.side_effect = [email_failure_count, ip_failure_count]

    with pytest.raises(LoginLockedError):
        await service.login(LoginRequest(email="user@example.com", password="x"), _CLIENT)

    lock = repository.create_login_lock.await_args.args[0]
    failed_at = repository.create_login_failure.await_args.args[0].failed_at
    assert (lock.scope, lock.ip_address) == (scope, ip_address)
    assert lock.locked_until == failed_at + timedelta(minutes=lock_minutes)


async def test_login_correct_password_clears_failures(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response(AccountStatus.STOPPED)

    with pytest.raises(AccountStoppedError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    # 중지된 계정이어도 비밀번호는 맞았으므로 실패로 세지 않는다
    repository.create_login_failure.assert_not_awaited()
    repository.delete_login_failures.assert_awaited_once_with("user@example.com")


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

    tokens = await service.refresh("old", _CLIENT)

    repository.update_refresh_token_hash.assert_awaited_once_with(
        3, hash_token("old"), hash_token(tokens.refresh_token), session.expires_at
    )
    assert tokens.refresh_token != "old"
    assert tokens.response.session_expires_at == session.expires_at
    assert 0 < tokens.refresh_cookie_max_age <= 3 * 60 * 60


async def test_extend_valid_token_moves_session_end_and_rotates(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    session = build_auth_session(
        build_account(id=7),
        id=3,
        refresh_token="old",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    repository.get_auth_session_by_refresh_token_hash.return_value = session
    repository.update_refresh_token_hash.return_value = True
    account_service.get_account.return_value = _account_response()
    before = datetime.now(UTC)

    tokens = await service.extend("old", _CLIENT)

    expires_at = repository.update_refresh_token_hash.await_args.args[3]
    assert before + timedelta(hours=3) <= expires_at <= datetime.now(UTC) + timedelta(hours=3)
    assert tokens.response.session_expires_at == expires_at
    assert tokens.refresh_token != "old"
    assert tokens.refresh_cookie_max_age > 2 * 60 * 60


async def test_extend_ended_session_raises_session_expired(
    service: AuthSessionService, repository: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7), expires_at=datetime.now(UTC) - timedelta(seconds=1)
    )

    with pytest.raises(SessionExpiredError):
        await service.extend("token", _CLIENT)

    repository.update_refresh_token_hash.assert_not_awaited()


async def test_refresh_without_cookie_raises_session_expired(service: AuthSessionService) -> None:
    with pytest.raises(SessionExpiredError):
        await service.refresh(None, _CLIENT)


async def test_refresh_previous_token_reused_revokes_session(
    service: AuthSessionService, repository: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = None
    repository.get_auth_session_by_previous_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7), id=3
    )

    with pytest.raises(SessionExpiredError):
        await service.refresh("stolen", _CLIENT)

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
        await service.refresh("token", _CLIENT)

    repository.update_refresh_token_hash.assert_not_awaited()


async def test_refresh_session_ended_by_new_login_raises_session_replaced(
    service: AuthSessionService, repository: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7),
        revoked_at=datetime.now(UTC),
        revoked_reason=SessionRevokeReason.NEW_LOGIN,
    )

    with pytest.raises(SessionReplacedError):
        await service.refresh("token", _CLIENT)

    repository.update_refresh_token_hash.assert_not_awaited()


async def test_refresh_stopped_account_raises_account_stopped(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    account_service.get_account.return_value = _account_response(AccountStatus.STOPPED)

    with pytest.raises(AccountStoppedError):
        await service.refresh("token", _CLIENT)


async def test_refresh_concurrent_update_lost_raises_session_expired(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    account_service.get_account.return_value = _account_response()
    repository.update_refresh_token_hash.return_value = False

    with pytest.raises(SessionExpiredError):
        await service.refresh("token", _CLIENT)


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

    await service.logout(current, _CLIENT)

    repository.update_revoked.assert_awaited_once()
    assert repository.update_revoked.await_args.args[0] == 3
    assert repository.update_revoked.await_args.args[2] == SessionRevokeReason.LOGOUT


def _login_lock(locked_until: datetime) -> LoginLock:
    return LoginLock(
        email="user@example.com",
        scope=LoginLockScope.EMAIL,
        ip_address=None,
        locked_until=locked_until,
    )


async def test_login_success_records_self_action(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    repository.create_auth_session.return_value = build_auth_session(build_account(id=7), id=3)

    await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.reason) == (AuditEvent.LOGIN_SUCCEEDED, None)
    assert (entry.actor_account_id, entry.target_account_id) == (7, 7)
    assert (entry.login_email, entry.ip_address) == ("user@example.com", "10.0.0.1")


@pytest.mark.parametrize(
    ("account_id", "reason"),
    [(None, AuditReason.UNKNOWN_EMAIL), (7, AuditReason.WRONG_CREDENTIAL)],
)
async def test_login_failure_records_reason_without_actor(
    service: AuthSessionService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    account_id: int | None,
    reason: AuditReason,
) -> None:
    account_service.verify_credentials.return_value = None
    account_service.get_account_id_by_email.return_value = account_id

    with pytest.raises(LoginFailedError):
        await service.login(LoginRequest(email="user@example.com", password="x"), _CLIENT)

    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.reason) == (AuditEvent.LOGIN_FAILED, reason)
    assert (entry.actor_account_id, entry.target_account_id) == (None, account_id)


async def test_login_reaching_limit_records_failure_and_lock(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    account_service.verify_credentials.return_value = None
    repository.count_login_failures.side_effect = [1, 5]

    with pytest.raises(LoginLockedError):
        await service.login(LoginRequest(email="user@example.com", password="x"), _CLIENT)

    assert _recorded(audit_service) == [
        (AuditEvent.LOGIN_FAILED, AuditReason.UNKNOWN_EMAIL),
        (AuditEvent.LOGIN_LOCKED, AuditReason.EMAIL_AND_IP),
    ]


async def test_login_rejections_record_reason(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    repository.get_active_login_lock.return_value = _login_lock(datetime.now(UTC))
    with pytest.raises(LoginLockedError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)
    repository.get_active_login_lock.return_value = None
    account_service.verify_credentials.return_value = _account_response(AccountStatus.STOPPED)
    with pytest.raises(AccountStoppedError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)
    account_service.verify_credentials.return_value = _account_response()
    repository.exists_active_auth_session.return_value = True
    with pytest.raises(DuplicateSessionError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    assert _recorded(audit_service) == [
        (AuditEvent.LOGIN_REJECTED, AuditReason.LOCKED),
        (AuditEvent.LOGIN_REJECTED, AuditReason.ACCOUNT_STOPPED),
        (AuditEvent.LOGIN_REJECTED, AuditReason.DUPLICATE_SESSION),
    ]


async def test_refresh_failures_record_reason(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    account = build_account(id=7)
    repository.get_auth_session_by_refresh_token_hash.return_value = None
    repository.get_auth_session_by_previous_refresh_token_hash.side_effect = [
        build_auth_session(account),
        None,
    ]
    for _ in range(2):
        with pytest.raises(SessionExpiredError):
            await service.refresh("token", _CLIENT)
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        account, revoked_at=datetime.now(UTC), revoked_reason=SessionRevokeReason.NEW_LOGIN
    )
    with pytest.raises(SessionReplacedError):
        await service.refresh("token", _CLIENT)
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(account)
    account_service.get_account.return_value = _account_response(AccountStatus.STOPPED)
    with pytest.raises(AccountStoppedError):
        await service.refresh("token", _CLIENT)
    # 쿠키 없이 온 요청은 남기지 않는다
    with pytest.raises(SessionExpiredError):
        await service.refresh(None, _CLIENT)

    assert _recorded(audit_service) == [
        (AuditEvent.REFRESH_FAILED, AuditReason.REUSE_DETECTED),
        (AuditEvent.REFRESH_FAILED, AuditReason.SESSION_EXPIRED),
        (AuditEvent.REFRESH_FAILED, AuditReason.SESSION_REPLACED),
        (AuditEvent.REFRESH_FAILED, AuditReason.ACCOUNT_STOPPED),
    ]


async def test_extend_records_extension_but_refresh_does_not(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    repository.update_refresh_token_hash.return_value = True
    account_service.get_account.return_value = _account_response()

    await service.refresh("token", _CLIENT)
    await service.extend("token", _CLIENT)

    assert _recorded(audit_service) == [(AuditEvent.SESSION_EXTENDED, None)]


async def test_logout_records_self_action(
    service: AuthSessionService, audit_service: AsyncMock
) -> None:
    current = CurrentAccount(account_id=7, session_id=3, account_type=AccountType.USER, center_id=1)

    await service.logout(current, _CLIENT)

    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.actor_account_id, entry.target_account_id) == (
        AuditEvent.LOGOUT,
        7,
        7,
    )
