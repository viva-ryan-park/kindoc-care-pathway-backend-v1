"""AuthSessionService 단위 테스트 — repository 와 계정 service 를 mock 으로 바꿔 규칙만 본다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pyotp
import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.accounts.schemas import AccountResponse, TotpCredential
from app.accounts.service import AccountService
from app.audit_logs.service import AuditLogService
from app.auth_sessions.exceptions import (
    AccountInactiveError,
    AccountStoppedError,
    CurrentPasswordMismatchError,
    DuplicateSessionError,
    LoginFailedError,
    LoginLockedError,
    PasswordChangeRequiredError,
    RefreshAccountStoppedError,
    RefreshSessionEndedError,
    RefreshSessionExpiredError,
    SessionExpiredError,
    SessionReplacedError,
    TotpAlreadyRegisteredError,
    TotpConfirmFailedError,
    TotpInvalidError,
    TotpRequiredError,
    TotpSetupRequiredError,
    UnauthenticatedError,
)
from app.auth_sessions.repository import AuthSessionRepository
from app.auth_sessions.schemas import (
    ClientInfo,
    CurrentAccount,
    LoginRequest,
    PasswordChangeRequest,
    TotpConfirmRequest,
)
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings
from app.core.exceptions import BusinessRuleError
from app.db.models import Account, LoginLock
from app.enums.accounts import AccountStatus, AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.enums.auth_sessions import LoginLockScope, SessionRevokeReason
from app.lib.encryption import decrypt_text, encrypt_text
from app.lib.tokens import decode_access_token, hash_token
from app.lib.totp import generate_totp_secret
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


def _current(
    account_type: AccountType = AccountType.USER, *, is_totp_registered: bool = False
) -> CurrentAccount:
    return CurrentAccount(
        account_id=7,
        session_id=3,
        account_type=account_type,
        center_id=1 if account_type == AccountType.USER else None,
        is_totp_registered=is_totp_registered,
        is_password_change_required=False,
    )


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


async def test_login_stopped_account_correct_password_is_not_failure(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response(AccountStatus.STOPPED)

    with pytest.raises(AccountStoppedError):
        await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

    # 중지된 계정이어도 비밀번호는 맞았으므로 실패로 세지 않는다
    repository.create_login_failure.assert_not_awaited()


async def test_login_success_clears_failures(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    repository.create_auth_session.return_value = build_auth_session(build_account(id=7), id=3)

    await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)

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

    with pytest.raises(RefreshSessionExpiredError):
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

    with pytest.raises(RefreshSessionExpiredError):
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

    with pytest.raises(RefreshSessionExpiredError):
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

    with pytest.raises(SessionReplacedError) as error_info:
        await service.refresh("token", _CLIENT)

    assert isinstance(error_info.value, RefreshSessionEndedError)
    repository.update_refresh_token_hash.assert_not_awaited()


async def test_refresh_stopped_account_raises_account_stopped(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    account_service.get_account.return_value = _account_response(AccountStatus.STOPPED)

    with pytest.raises(RefreshAccountStoppedError):
        await service.refresh("token", _CLIENT)


async def test_refresh_concurrent_update_lost_raises_session_expired_keeping_cookie(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    repository.get_auth_session_by_refresh_token_hash.return_value = build_auth_session(
        build_account(id=7)
    )
    account_service.get_account.return_value = _account_response()
    repository.update_refresh_token_hash.return_value = False

    with pytest.raises(SessionExpiredError) as error_info:
        await service.refresh("token", _CLIENT)

    # 먼저 성공한 요청이 준 새 쿠키를 지우지 않는다
    assert not isinstance(error_info.value, RefreshSessionEndedError)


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
        account_id=7,
        session_id=3,
        account_type=AccountType.USER,
        center_id=11,
        is_totp_registered=False,
        is_password_change_required=False,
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
    current = _current()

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
    current = _current()

    await service.logout(current, _CLIENT)

    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.actor_account_id, entry.target_account_id) == (
        AuditEvent.LOGOUT,
        7,
        7,
    )


def _register_totp(
    account: Account, account_service: AsyncMock, last_used_step: int | None = None
) -> str:
    """계정에 2차 인증을 등록한 상태로 만들고 비밀값을 돌려준다."""
    secret = generate_totp_secret()
    account.totp_registered_at = datetime.now(UTC)
    account_service.get_totp_credential.return_value = TotpCredential(
        totp_secret_encrypted=encrypt_text(secret, _TOTP_KEY), last_used_step=last_used_step
    )
    account_service.record_totp_use.return_value = True
    return secret


async def _token_for(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    account_type: AccountType,
    *,
    is_totp_registered: bool,
) -> str:
    """로그인해 액세스 토큰을 받고, 요청 때 읽을 세션을 그 계정으로 맞춘다."""
    account = build_account(id=7, account_type=account_type, center_id=None)
    totp_code = None
    if is_totp_registered:
        secret = _register_totp(account, account_service)
        totp_code = pyotp.TOTP(secret).now()
    account_service.verify_credentials.return_value = AccountResponse.model_validate(account)
    repository.create_auth_session.return_value = build_auth_session(account, id=3)
    tokens = await service.login(
        LoginRequest(email="user@example.com", password=PASSWORD, totp_code=totp_code), _CLIENT
    )
    repository.get_auth_session_with_account.return_value = build_auth_session(account, id=3)
    return tokens.response.access_token


async def test_authenticate_admin_without_totp_raises_totp_setup_required(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    token = await _token_for(
        service, repository, account_service, AccountType.ADMIN, is_totp_registered=False
    )

    with pytest.raises(TotpSetupRequiredError):
        await service.authenticate(token)


async def test_authenticate_admin_without_totp_on_setup_api_returns_account(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    token = await _token_for(
        service, repository, account_service, AccountType.ADMIN, is_totp_registered=False
    )

    current = await service.authenticate(token, is_totp_setup_allowed=True)

    assert (current.account_type, current.is_totp_registered) == (AccountType.ADMIN, False)


@pytest.mark.parametrize(
    ("account_type", "is_totp_registered"),
    [(AccountType.ADMIN, True), (AccountType.USER, False), (AccountType.USER, True)],
)
async def test_authenticate_registered_admin_or_user_returns_account(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    account_type: AccountType,
    is_totp_registered: bool,
) -> None:
    # 병원 담당자는 2차 인증이 선택이다 (LG-03)
    token = await _token_for(
        service, repository, account_service, account_type, is_totp_registered=is_totp_registered
    )

    current = await service.authenticate(token)

    assert current.is_totp_registered is is_totp_registered


async def test_start_totp_setup_returns_new_secret_and_uri_without_saving(
    service: AuthSessionService, account_service: AsyncMock
) -> None:
    account_service.get_account.return_value = _account_response()

    first = await service.start_totp_setup(_current(AccountType.ADMIN))
    second = await service.start_totp_setup(_current(AccountType.ADMIN))

    assert first.secret != second.secret
    assert first.otpauth_uri.startswith("otpauth://totp/")
    assert first.secret in first.otpauth_uri
    account_service.register_totp.assert_not_awaited()


async def test_start_totp_setup_already_registered_raises_conflict(
    service: AuthSessionService,
) -> None:
    with pytest.raises(TotpAlreadyRegisteredError):
        await service.start_totp_setup(_current(is_totp_registered=True))


async def test_confirm_totp_valid_code_saves_encrypted_secret_and_records(
    service: AuthSessionService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    account_service.register_totp.return_value = True
    secret = generate_totp_secret()
    now = datetime.now(UTC)

    await service.confirm_totp(
        _current(AccountType.ADMIN),
        TotpConfirmRequest(secret=secret, code=pyotp.TOTP(secret).at(now)),
        _CLIENT,
    )

    data = account_service.register_totp.await_args.args[0]
    assert data.account_id == 7
    assert data.totp_secret_encrypted != secret
    assert decrypt_text(data.totp_secret_encrypted, _TOTP_KEY) == secret
    assert data.used_step == pyotp.TOTP(secret).timecode(now)
    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.actor_account_id, entry.target_account_id) == (
        AuditEvent.TOTP_REGISTERED,
        7,
        7,
    )


async def test_confirm_totp_wrong_code_raises_and_saves_nothing(
    service: AuthSessionService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    secret = generate_totp_secret()
    wrong_code = pyotp.TOTP(secret).at(datetime.now(UTC) - timedelta(minutes=5))

    with pytest.raises(TotpConfirmFailedError):
        await service.confirm_totp(
            _current(AccountType.ADMIN), TotpConfirmRequest(secret=secret, code=wrong_code), _CLIENT
        )

    account_service.register_totp.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_confirm_totp_already_registered_raises_conflict(
    service: AuthSessionService, account_service: AsyncMock
) -> None:
    secret = generate_totp_secret()

    with pytest.raises(TotpAlreadyRegisteredError):
        await service.confirm_totp(
            _current(is_totp_registered=True),
            TotpConfirmRequest(secret=secret, code=pyotp.TOTP(secret).now()),
            _CLIENT,
        )

    account_service.register_totp.assert_not_awaited()


async def test_confirm_totp_registered_concurrently_raises_conflict_without_record(
    service: AuthSessionService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    # 같은 계정의 다른 등록이 먼저 들어가 조건부 저장이 아무것도 바꾸지 않았다
    account_service.register_totp.return_value = False
    secret = generate_totp_secret()

    with pytest.raises(TotpAlreadyRegisteredError):
        await service.confirm_totp(
            _current(AccountType.ADMIN),
            TotpConfirmRequest(secret=secret, code=pyotp.TOTP(secret).now()),
            _CLIENT,
        )

    audit_service.record.assert_not_awaited()


def _totp_login(
    account: Account,
    account_service: AsyncMock,
    repository: AsyncMock,
    *,
    last_used_step: int | None = None,
) -> pyotp.TOTP:
    """2차 인증을 등록한 관리자가 비밀번호를 맞게 넣은 상태."""
    totp = pyotp.TOTP(_register_totp(account, account_service, last_used_step))
    account_service.verify_credentials.return_value = AccountResponse.model_validate(account)
    repository.create_auth_session.return_value = build_auth_session(account, id=3)
    return totp


def _admin() -> Account:
    return build_account(id=7, account_type=AccountType.ADMIN, center_id=None)


def _login_request(totp_code: str | None, *, end_previous_session: bool = False) -> LoginRequest:
    return LoginRequest(
        email="user@example.com",
        password=PASSWORD,
        totp_code=totp_code,
        end_previous_session=end_previous_session,
    )


async def test_login_totp_registered_without_code_raises_required_and_counts_nothing(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    _totp_login(_admin(), account_service, repository)

    with pytest.raises(TotpRequiredError):
        await service.login(_login_request(None), _CLIENT)

    # 번호를 묻는 단계일 뿐이라 실패로 세지도, 지난 실패를 지우지도 않는다
    repository.create_login_failure.assert_not_awaited()
    repository.delete_login_failures.assert_not_awaited()
    repository.create_auth_session.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_login_totp_valid_code_issues_tokens_and_marks_step_used(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    totp = _totp_login(_admin(), account_service, repository)
    now = datetime.now(UTC)

    tokens = await service.login(_login_request(totp.at(now)), _CLIENT)

    assert tokens.response.access_token
    account_service.record_totp_use.assert_awaited_once_with(7, totp.timecode(now))
    repository.delete_login_failures.assert_awaited_once_with("user@example.com")
    assert _recorded(audit_service) == [
        (AuditEvent.LOGIN_SUCCEEDED, None),
        (AuditEvent.TOTP_VERIFIED, None),
    ]


async def test_login_totp_wrong_code_counts_failure_and_raises_invalid(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    totp = _totp_login(_admin(), account_service, repository)
    account_service.get_account_id_by_email.return_value = 7

    with pytest.raises(TotpInvalidError):
        await service.login(
            _login_request(totp.at(datetime.now(UTC) - timedelta(minutes=5))), _CLIENT
        )

    repository.create_login_failure.assert_awaited_once()
    repository.delete_login_failures.assert_not_awaited()
    repository.create_auth_session.assert_not_awaited()
    assert _recorded(audit_service) == [(AuditEvent.TOTP_FAILED, AuditReason.WRONG_TOTP_CODE)]


async def test_login_totp_wrong_code_at_limit_locks(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    totp = _totp_login(_admin(), account_service, repository)
    repository.count_login_failures.return_value = 10

    with pytest.raises(LoginLockedError):
        await service.login(
            _login_request(totp.at(datetime.now(UTC) - timedelta(minutes=5))), _CLIENT
        )

    repository.create_login_lock.assert_awaited_once()
    assert _recorded(audit_service)[-1] == (AuditEvent.LOGIN_LOCKED, AuditReason.EMAIL)


async def test_login_totp_code_of_used_step_raises_invalid(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    now = datetime.now(UTC)
    secret_totp = _totp_login(_admin(), account_service, repository)
    credential = account_service.get_totp_credential.return_value
    account_service.get_totp_credential.return_value = TotpCredential(
        totp_secret_encrypted=credential.totp_secret_encrypted,
        last_used_step=secret_totp.timecode(now),
    )

    with pytest.raises(TotpInvalidError):
        await service.login(_login_request(secret_totp.at(now)), _CLIENT)

    repository.create_auth_session.assert_not_awaited()


async def test_login_totp_used_concurrently_raises_invalid_and_records_reuse(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    # 같은 번호로 먼저 들어온 로그인이 그 구간을 이미 썼다
    totp = _totp_login(_admin(), account_service, repository)
    account_service.record_totp_use.return_value = False

    with pytest.raises(TotpInvalidError):
        await service.login(_login_request(totp.now()), _CLIENT)

    repository.create_auth_session.assert_not_awaited()
    repository.create_login_failure.assert_awaited_once()
    assert _recorded(audit_service) == [(AuditEvent.TOTP_FAILED, AuditReason.TOTP_REUSED)]


async def test_login_totp_duplicate_session_keeps_code_usable_for_retry(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    totp = _totp_login(_admin(), account_service, repository)
    repository.exists_active_auth_session.return_value = True
    code = totp.now()

    with pytest.raises(DuplicateSessionError):
        await service.login(_login_request(code), _CLIENT)
    account_service.record_totp_use.assert_not_awaited()
    tokens = await service.login(_login_request(code, end_previous_session=True), _CLIENT)

    assert tokens.response.access_token
    account_service.record_totp_use.assert_awaited_once()


async def test_login_totp_not_registered_ignores_code(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    account_service.verify_credentials.return_value = _account_response()
    repository.create_auth_session.return_value = build_auth_session(build_account(id=7), id=3)

    await service.login(_login_request("123456"), _CLIENT)

    account_service.get_totp_credential.assert_not_awaited()
    account_service.record_totp_use.assert_not_awaited()


async def test_login_totp_reset_after_password_check_raises_login_failed(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    totp = _totp_login(_admin(), account_service, repository)
    account_service.get_totp_credential.return_value = None

    with pytest.raises(LoginFailedError):
        await service.login(_login_request(totp.now()), _CLIENT)


def _password_change(current_password: str = PASSWORD) -> PasswordChangeRequest:
    return PasswordChangeRequest(
        current_password=current_password,
        new_password="NewPassword2@",  # pragma: allowlist secret (테스트 전용 값)
    )


@pytest.fixture
def password_owner(account_service: AsyncMock) -> AsyncMock:
    """비밀번호를 바꾸려는 계정(7, user@example.com). 현재 비밀번호는 맞는 상태."""
    account_service.get_account.return_value = _account_response()
    account_service.verify_credentials.return_value = _account_response()
    return account_service


async def test_change_password_valid_changes_and_ends_all_sessions(
    service: AuthSessionService,
    repository: AsyncMock,
    password_owner: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    await service.change_password(_current(), _password_change(), _CLIENT)

    password_owner.change_password.assert_awaited_once()
    call = password_owner.change_password.await_args
    assert call.args == (7, "NewPassword2@")
    assert call.kwargs["history_count"] == 3
    repository.update_revoked_for_account.assert_awaited_once()
    revoke_args = repository.update_revoked_for_account.await_args.args
    assert (revoke_args[0], revoke_args[2]) == (7, SessionRevokeReason.CREDENTIAL_CHANGED)
    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.actor_account_id, entry.target_account_id) == (
        AuditEvent.CREDENTIAL_CHANGED,
        7,
        7,
    )


async def test_change_password_wrong_current_counts_failure_and_changes_nothing(
    service: AuthSessionService,
    repository: AsyncMock,
    password_owner: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    password_owner.verify_credentials.return_value = None
    password_owner.get_account_id_by_email.return_value = 7

    with pytest.raises(CurrentPasswordMismatchError):
        await service.change_password(_current(), _password_change("Wrong1!pw"), _CLIENT)

    failure = repository.create_login_failure.await_args.args[0]
    assert (failure.email, failure.account_id) == ("user@example.com", 7)
    password_owner.change_password.assert_not_awaited()
    repository.update_revoked_for_account.assert_not_awaited()
    assert _recorded(audit_service) == [
        (AuditEvent.CREDENTIAL_CHANGE_FAILED, AuditReason.WRONG_CREDENTIAL)
    ]


async def test_change_password_wrong_current_at_limit_locks(
    service: AuthSessionService, repository: AsyncMock, password_owner: AsyncMock
) -> None:
    password_owner.verify_credentials.return_value = None
    repository.count_login_failures.return_value = 10

    with pytest.raises(LoginLockedError):
        await service.change_password(_current(), _password_change("Wrong1!pw"), _CLIENT)

    repository.create_login_lock.assert_awaited_once()


async def test_change_password_while_locked_rejects_without_checking(
    service: AuthSessionService,
    repository: AsyncMock,
    password_owner: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    repository.get_active_login_lock.return_value = _login_lock(datetime.now(UTC))

    with pytest.raises(LoginLockedError):
        await service.change_password(_current(), _password_change(), _CLIENT)

    password_owner.verify_credentials.assert_not_awaited()
    password_owner.change_password.assert_not_awaited()
    assert _recorded(audit_service) == [(AuditEvent.CREDENTIAL_CHANGE_FAILED, AuditReason.LOCKED)]


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("PASSWORD_POLICY_VIOLATION", AuditReason.POLICY_VIOLATED),
        ("PASSWORD_REUSED", AuditReason.RECENTLY_USED),
    ],
)
async def test_change_password_rejected_new_password_records_reason_and_raises(
    service: AuthSessionService,
    repository: AsyncMock,
    password_owner: AsyncMock,
    audit_service: AsyncMock,
    code: str,
    reason: AuditReason,
) -> None:
    # 계정 service 가 던지는 예외와 같은 오류 코드를 가진 예외
    rejected_error = type("RejectedError", (BusinessRuleError,), {"code": code})
    password_owner.change_password.side_effect = rejected_error()

    with pytest.raises(BusinessRuleError):
        await service.change_password(_current(), _password_change(), _CLIENT)

    repository.update_revoked_for_account.assert_not_awaited()
    repository.create_login_failure.assert_not_awaited()
    assert _recorded(audit_service) == [(AuditEvent.CREDENTIAL_CHANGE_FAILED, reason)]


async def _token_for_password_reset(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    account_type: AccountType,
) -> str:
    """비밀번호가 초기화되어 바꿔야 하는 계정(2차 인증 미등록)으로 로그인한 토큰."""
    account = build_account(id=7, account_type=account_type, center_id=None)
    account.password_change_required = True
    account_service.verify_credentials.return_value = AccountResponse.model_validate(account)
    repository.create_auth_session.return_value = build_auth_session(account, id=3)
    tokens = await service.login(LoginRequest(email="user@example.com", password=PASSWORD), _CLIENT)
    repository.get_auth_session_with_account.return_value = build_auth_session(account, id=3)
    return tokens.response.access_token


@pytest.mark.parametrize("account_type", [AccountType.USER, AccountType.ADMIN])
@pytest.mark.parametrize("is_totp_setup_allowed", [False, True])
async def test_authenticate_password_change_required_raises_before_totp_check(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    account_type: AccountType,
    is_totp_setup_allowed: bool,
) -> None:
    # 관리자의 2차 인증 등록보다 비밀번호 변경이 먼저다
    token = await _token_for_password_reset(service, repository, account_service, account_type)

    with pytest.raises(PasswordChangeRequiredError):
        await service.authenticate(token, is_totp_setup_allowed=is_totp_setup_allowed)


async def test_authenticate_password_change_required_on_change_api_returns_account(
    service: AuthSessionService, repository: AsyncMock, account_service: AsyncMock
) -> None:
    token = await _token_for_password_reset(service, repository, account_service, AccountType.ADMIN)

    current = await service.authenticate(
        token, is_password_change_allowed=True, is_totp_setup_allowed=True
    )

    assert current.is_password_change_required is True


def _account_last_active(
    days_ago: float,
    *,
    released_days_ago: float | None = None,
    account_type: AccountType = AccountType.USER,
) -> Account:
    """계정을 만들고 마지막으로 로그인한 지 days_ago 일 지난 계정."""
    account = build_account(id=7, account_type=account_type)
    now = datetime.now(UTC)
    account.created_at = now - timedelta(days=400)
    account.last_login_at = now - timedelta(days=days_ago)
    if released_days_ago is not None:
        account.inactivity_released_at = now - timedelta(days=released_days_ago)
    return account


async def test_login_inactive_account_rejects_without_counting_failure(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    audit_service: AsyncMock,
) -> None:
    account_service.verify_credentials.return_value = AccountResponse.model_validate(
        _account_last_active(91)
    )

    with pytest.raises(AccountInactiveError):
        await service.login(_login_request(None), _CLIENT)

    repository.create_login_failure.assert_not_awaited()
    repository.create_auth_session.assert_not_awaited()
    assert _recorded(audit_service) == [(AuditEvent.LOGIN_REJECTED, AuditReason.ACCOUNT_INACTIVE)]


@pytest.mark.parametrize(
    ("days_ago", "released_days_ago"),
    [(89, None), (91, 1), (91, 89)],
)
async def test_login_within_inactive_days_succeeds(
    service: AuthSessionService,
    repository: AsyncMock,
    account_service: AsyncMock,
    days_ago: float,
    released_days_ago: float | None,
) -> None:
    # 마지막 로그인이 오래되어도 관리자가 차단을 푼 시각부터 다시 센다
    account = _account_last_active(days_ago, released_days_ago=released_days_ago)
    account_service.verify_credentials.return_value = AccountResponse.model_validate(account)
    repository.create_auth_session.return_value = build_auth_session(account, id=3)

    tokens = await service.login(_login_request(None), _CLIENT)

    assert tokens.response.access_token


async def test_login_never_logged_in_counts_from_creation(
    service: AuthSessionService, account_service: AsyncMock
) -> None:
    account = build_account(id=7)
    account.created_at = datetime.now(UTC) - timedelta(days=91)
    account_service.verify_credentials.return_value = AccountResponse.model_validate(account)

    with pytest.raises(AccountInactiveError):
        await service.login(_login_request(None), _CLIENT)


async def test_login_inactive_checked_after_stopped_and_before_totp(
    service: AuthSessionService, account_service: AsyncMock
) -> None:
    stopped = _account_last_active(91)
    stopped.status = AccountStatus.STOPPED
    totp_admin = _account_last_active(91, account_type=AccountType.ADMIN)
    totp_admin.totp_registered_at = datetime.now(UTC)
    account_service.verify_credentials.side_effect = [
        AccountResponse.model_validate(stopped),
        AccountResponse.model_validate(totp_admin),
    ]

    with pytest.raises(AccountStoppedError):
        await service.login(_login_request(None), _CLIENT)
    # 2차 인증 번호를 묻기 전에 막는다
    with pytest.raises(AccountInactiveError):
        await service.login(_login_request(None), _CLIENT)
