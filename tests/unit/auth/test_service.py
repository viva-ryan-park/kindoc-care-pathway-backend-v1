"""AuthService 단위 테스트 — 계정 서비스를 mock 으로 바꿔 토큰 발급과 로그인 기록만 본다."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pyotp
import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.accounts.schemas import (
    LoginAccount,
    LoginCheck,
    LoginCheckOutcome,
    PasswordChangeCheck,
    PasswordChangeOutcome,
    TotpCredential,
)
from app.accounts.service import AccountService
from app.audit_logs.schemas import ANONYMOUS_ACTOR, AuditActor, AuditEntry
from app.audit_logs.service import AuditLogService
from app.auth.exceptions import (
    AccountInactiveError,
    AccountLockedError,
    AccountManagerRequiredError,
    AccountStoppedError,
    AdminRequiredError,
    CurrentPasswordMismatchError,
    DuplicateSessionError,
    LoginFailedError,
    LoginLockedError,
    PasswordChangeRequiredError,
    PasswordReusedError,
    RefreshAccountInactiveError,
    RefreshAccountStoppedError,
    SessionExpiredError,
    SessionReplacedError,
    SessionTokenInvalidError,
    TotpAlreadyRegisteredError,
    TotpInvalidError,
    TotpSetupRequiredError,
    UnauthenticatedError,
)
from app.auth.schemas import (
    ClientInfo,
    CurrentAccount,
    LoginRequest,
    PasswordChangeRequest,
    TotpConfirmRequest,
)
from app.auth.service import AuthService
from app.core.config import Settings
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditReason, AuditTargetType
from app.enums.login_locks import LoginLockScope
from app.lib.encryption import decrypt_text, encrypt_text
from app.lib.tokens import (
    decode_access_token,
    decode_refresh_token,
    encode_access_token,
    encode_refresh_token,
    hash_token,
)
from app.login_locks.schemas import LoginLockState
from app.login_locks.service import LoginLockService
from tests.factories.accounts import PASSWORD, build_session_account
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

_JWT_SECRET = "unit-test-only-jwt-secret-for-auth-service-" + "0" * 30  # pragma: allowlist secret
_USER_KEY = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f"
_CLIENT = ClientInfo(ip_address="203.0.113.7", user_agent="Mozilla/5.0")


@pytest.fixture
def account_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccountService, instance=True)
    mock.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.PASSED,
        account_id=5,
        account=LoginAccount(
            id=5,
            user_key=_USER_KEY,
            name="김담당",
            account_role=AccountRole.USER,
            center_id=7,
            is_password_change_required=False,
            is_totp_registered=False,
            is_totp_setup_required=False,
            has_active_session=False,
        ),
    )
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.auth.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def login_lock_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(LoginLockService, instance=True)
    mock.get_lock.return_value = None
    mock.record_failure.return_value = None
    return mock


@pytest.fixture
def service(
    account_service: AsyncMock, audit_service: AsyncMock, login_lock_service: AsyncMock
) -> AuthService:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_JWT_SECRET),
        innerpink_base_url="http://innerpink.invalid",
        innerpink_api_key=SecretStr("unit-test-only-innerpink-key"),  # pragma: allowlist secret
        ai_callback_api_key=SecretStr(
            "unit-test-only-ai-callback-key-" + "0" * 40
        ),  # pragma: allowlist secret
        ai_user_key_secret=SecretStr(
            "unit-test-only-ai-user-key-secret-" + "0" * 40
        ),  # pragma: allowlist secret
        innerpink_preview_jwt_private_key=SecretStr(TEST_PREVIEW_PRIVATE_KEY),
        totp_encryption_key=SecretStr(TEST_TOTP_ENCRYPTION_KEY),
        login_token_seconds=3600,
        refreshed_access_token_seconds=10800,
        refreshed_refresh_token_seconds=7200,
    )
    return AuthService(account_service, audit_service, login_lock_service, settings)


def _request(*, is_force: bool = False) -> LoginRequest:
    return LoginRequest.model_validate(
        {"email": "kim@kindoc.care", "password": PASSWORD, "is_force": is_force}, by_name=True
    )


def _with_active_session(account_service: AsyncMock) -> None:
    check: LoginCheck = account_service.verify_login.return_value
    assert check.account is not None
    account = check.account.model_copy(update={"has_active_session": True})
    account_service.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.PASSED, account_id=5, account=account
    )


_USER_ACTOR = AuditActor(account_id=5, name="김담당", actor_type=AuditActorType.USER, center_id=7)


async def test_login_valid_credentials_issues_tokens_for_account(
    service: AuthService, account_service: AsyncMock
) -> None:
    result = await service.login(_request(), _CLIENT)

    # 미사용 기간은 설정 기본값(90일)을 넘긴다.
    account_service.verify_login.assert_awaited_once_with(
        "kim@kindoc.care", PASSWORD, inactive_days=90
    )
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


async def test_login_valid_credentials_returns_name_and_account_role(
    service: AuthService,
) -> None:
    result = await service.login(_request(), _CLIENT)

    assert (result.response.name, result.response.account_role) == ("김담당", AccountRole.USER)


@pytest.mark.parametrize(
    ("check", "error", "action", "reason", "target_id"),
    [
        (
            LoginCheck(outcome=LoginCheckOutcome.UNKNOWN_EMAIL),
            LoginFailedError,
            AuditAction.LOGIN_FAILED,
            AuditReason.UNKNOWN_EMAIL,
            None,
        ),
        (
            LoginCheck(outcome=LoginCheckOutcome.WRONG_CREDENTIAL, account_id=5),
            LoginFailedError,
            AuditAction.LOGIN_FAILED,
            AuditReason.WRONG_CREDENTIAL,
            "5",
        ),
        (
            LoginCheck(outcome=LoginCheckOutcome.STOPPED, account_id=5),
            AccountStoppedError,
            AuditAction.LOGIN_REJECTED,
            AuditReason.ACCOUNT_STOPPED,
            "5",
        ),
        (
            LoginCheck(outcome=LoginCheckOutcome.INACTIVE, account_id=5),
            AccountInactiveError,
            AuditAction.LOGIN_REJECTED,
            AuditReason.ACCOUNT_INACTIVE,
            "5",
        ),
    ],
)
async def test_login_failed_check_records_anonymous_and_raises(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    check: LoginCheck,
    error: type[Exception],
    action: AuditAction,
    reason: AuditReason,
    target_id: str | None,
) -> None:
    account_service.verify_login.return_value = check

    with pytest.raises(error):
        await service.login(_request(), _CLIENT)

    account_service.record_login.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=action,
            actor=ANONYMOUS_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id=target_id,
            reason=reason,
            login_email="kim@kindoc.care",
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    )


async def test_login_valid_credentials_records_login_succeeded_by_account(
    service: AuthService, audit_service: AsyncMock
) -> None:
    await service.login(_request(), _CLIENT)

    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.LOGIN_SUCCEEDED,
            actor=_USER_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            login_email="kim@kindoc.care",
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    )


async def test_login_admin_records_admin_actor(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    check: LoginCheck = account_service.verify_login.return_value
    assert check.account is not None
    admin = check.account.model_copy(update={"account_role": AccountRole.ADMIN, "center_id": None})
    account_service.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.PASSED, account_id=5, account=admin
    )

    await service.login(_request(), _CLIENT)

    entry: AuditEntry = audit_service.record.await_args.args[0]
    assert (entry.actor.actor_type, entry.actor.center_id) == (AuditActorType.ADMIN, None)


async def test_login_active_session_without_force_raises_duplicate_session(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    _with_active_session(account_service)

    with pytest.raises(DuplicateSessionError):
        await service.login(_request(), _CLIENT)

    account_service.record_login.assert_not_awaited()
    entry: AuditEntry = audit_service.record.await_args.args[0]
    assert (entry.action, entry.reason, entry.actor, entry.target_id) == (
        AuditAction.LOGIN_REJECTED,
        AuditReason.DUPLICATE_SESSION,
        ANONYMOUS_ACTOR,
        "5",
    )


async def test_login_active_session_with_force_issues_new_tokens(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    _with_active_session(account_service)

    result = await service.login(_request(is_force=True), _CLIENT)

    args = account_service.record_login.await_args
    assert args.kwargs["refresh_token_hash"] == hash_token(result.refresh_token)
    # 이전 로그인을 끝내고 들어왔다.
    entry: AuditEntry = audit_service.record.await_args.args[0]
    assert (entry.action, entry.reason) == (AuditAction.LOGIN_SUCCEEDED, AuditReason.NEW_LOGIN)


def _refresh_token(*, expires_in: timedelta = timedelta(hours=1), secret: str = _JWT_SECRET) -> str:
    return encode_refresh_token(
        user_key=_USER_KEY, expires_at=datetime.now(UTC) + expires_in, secret=secret
    )


def _with_session_account(
    account_service: AsyncMock,
    refresh_token_hash: str,
    *,
    is_active: bool = True,
    is_inactive: bool = False,
) -> None:
    account_service.get_session_account.return_value = build_session_account(
        user_key=_USER_KEY,
        is_active=is_active,
        refresh_token_hash=refresh_token_hash,
        is_inactive=is_inactive,
    )
    account_service.replace_refresh_token.return_value = True


async def test_refresh_valid_token_issues_tokens_with_refreshed_seconds(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))

    result = await service.refresh(current, _CLIENT)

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

    result = await service.refresh(current, _CLIENT)

    account_service.get_session_account.assert_awaited_once_with(_USER_KEY, inactive_days=90)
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
        await service.refresh(refresh_token, _CLIENT)


async def test_refresh_expired_token_raises_session_expired(service: AuthService) -> None:
    with pytest.raises(SessionExpiredError):
        await service.refresh(_refresh_token(expires_in=timedelta(seconds=-1)), _CLIENT)


@pytest.mark.parametrize(
    "refresh_token",
    ["not-a-jwt", _refresh_token(secret="other-secret-" + "0" * 60)],  # pragma: allowlist secret
)
async def test_refresh_invalid_token_raises_invalid_token(
    service: AuthService, refresh_token: str
) -> None:
    with pytest.raises(SessionTokenInvalidError):
        await service.refresh(refresh_token, _CLIENT)


async def test_refresh_unknown_account_raises_invalid_token(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = None

    with pytest.raises(SessionTokenInvalidError):
        await service.refresh(_refresh_token(), _CLIENT)


async def test_refresh_logged_out_account_raises_session_expired(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_session_account(account_service, "")

    with pytest.raises(SessionExpiredError):
        await service.refresh(_refresh_token(), _CLIENT)


async def test_refresh_other_stored_hash_raises_session_replaced(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_session_account(account_service, "a" * 64)

    with pytest.raises(SessionReplacedError):
        await service.refresh(_refresh_token(), _CLIENT)

    account_service.replace_refresh_token.assert_not_awaited()


async def test_refresh_stopped_account_raises_account_stopped(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current), is_active=False)

    with pytest.raises(RefreshAccountStoppedError):
        await service.refresh(current, _CLIENT)

    account_service.replace_refresh_token.assert_not_awaited()


async def test_refresh_hash_changed_before_saving_raises_session_replaced(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))
    account_service.replace_refresh_token.return_value = False

    with pytest.raises(SessionReplacedError):
        await service.refresh(current, _CLIENT)


def _access_token(
    *,
    refresh_token_hash: str = "a" * 64,
    expires_in: timedelta = timedelta(hours=1),
    secret: str = _JWT_SECRET,
) -> str:
    return encode_access_token(
        user_key=_USER_KEY,
        refresh_token_hash=refresh_token_hash,
        expires_at=datetime.now(UTC) + expires_in,
        secret=secret,
    )


async def test_authenticate_valid_token_returns_current_account(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = build_session_account(
        user_key=_USER_KEY, account_role=AccountRole.USER, center_id=7
    )

    account = await service.authenticate(_access_token(), _CLIENT)

    account_service.get_session_account.assert_awaited_once_with(_USER_KEY, inactive_days=90)
    assert account == CurrentAccount(
        id=5,
        user_key=_USER_KEY,
        name="김담당",
        account_role=AccountRole.USER,
        center_id=7,
        is_account_manager=False,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )


async def test_authenticate_valid_token_records_visit_with_client(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = build_session_account(user_key=_USER_KEY)
    before = datetime.now(UTC)

    await service.authenticate(_access_token(), _CLIENT)

    args = account_service.record_visit.await_args
    assert args.args == (5,)
    assert (args.kwargs["ip_address"], args.kwargs["user_agent"]) == ("203.0.113.7", "Mozilla/5.0")
    assert args.kwargs["visited_at"] >= before


@pytest.mark.parametrize(
    "access_token",
    [
        None,
        "",
        "not-a-jwt",
        _access_token(expires_in=timedelta(seconds=-1)),
        _access_token(secret="other-secret-" + "0" * 60),  # pragma: allowlist secret
    ],
)
async def test_authenticate_missing_or_bad_token_raises_unauthenticated(
    service: AuthService, account_service: AsyncMock, access_token: str | None
) -> None:
    with pytest.raises(UnauthenticatedError):
        await service.authenticate(access_token, _CLIENT)

    account_service.record_visit.assert_not_awaited()


@pytest.mark.parametrize(
    ("stored_hash", "is_active"),
    [
        # 로그아웃해서 비었다.
        ("", True),
        # 다른 곳의 로그인이나 토큰 갱신으로 바뀌었다.
        ("b" * 64, True),
        # 사용이 중지됐다. 끝난 로그인이 아닌데도 같은 오류로 알린다.
        ("a" * 64, False),
    ],
)
async def test_authenticate_ended_session_or_stopped_raises_unauthenticated(
    service: AuthService, account_service: AsyncMock, stored_hash: str, is_active: bool
) -> None:
    account_service.get_session_account.return_value = build_session_account(
        user_key=_USER_KEY, refresh_token_hash=stored_hash, is_active=is_active
    )

    with pytest.raises(UnauthenticatedError):
        await service.authenticate(_access_token(refresh_token_hash="a" * 64), _CLIENT)

    account_service.record_visit.assert_not_awaited()


async def test_authenticate_unknown_account_raises_unauthenticated(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = None

    with pytest.raises(UnauthenticatedError):
        await service.authenticate(_access_token(), _CLIENT)


def test_ensure_admin_hospital_account_raises_admin_required(service: AuthService) -> None:
    account = CurrentAccount(
        id=5,
        user_key=_USER_KEY,
        name="김담당",
        account_role=AccountRole.USER,
        center_id=7,
        is_account_manager=False,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )

    with pytest.raises(AdminRequiredError):
        service.ensure_admin(account)


def test_ensure_admin_admin_account_passes(service: AuthService) -> None:
    account = CurrentAccount(
        id=5,
        user_key=_USER_KEY,
        name="홍길동",
        account_role=AccountRole.ADMIN,
        center_id=None,
        is_account_manager=False,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )

    service.ensure_admin(account)


async def test_logout_clears_refresh_token_of_current_account(
    service: AuthService, account_service: AsyncMock
) -> None:
    account = CurrentAccount(
        id=5,
        user_key=_USER_KEY,
        name="김담당",
        account_role=AccountRole.USER,
        center_id=7,
        is_account_manager=False,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )

    await service.logout(account, _CLIENT)

    account_service.clear_refresh_token.assert_awaited_once_with(5)


async def test_logout_records_logout_by_account(
    service: AuthService, audit_service: AsyncMock
) -> None:
    account = CurrentAccount(
        id=5,
        user_key=_USER_KEY,
        name="김담당",
        account_role=AccountRole.USER,
        center_id=7,
        is_account_manager=False,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )

    await service.logout(account, _CLIENT)

    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.LOGOUT,
            actor=_USER_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    )


async def test_refresh_valid_token_records_nothing(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))

    await service.refresh(current, _CLIENT)

    audit_service.record.assert_not_awaited()


def _refresh_failure_entry(reason: AuditReason, target_id: str | None) -> AuditEntry:
    return AuditEntry(
        action=AuditAction.REFRESH_FAILED,
        actor=ANONYMOUS_ACTOR,
        target_type=AuditTargetType.ACCOUNT,
        target_id=target_id,
        reason=reason,
        ip_address="203.0.113.7",
        user_agent="Mozilla/5.0",
    )


@pytest.mark.parametrize(
    ("refresh_token", "reason"),
    [
        (None, AuditReason.SESSION_EXPIRED),
        (_refresh_token(expires_in=timedelta(seconds=-1)), AuditReason.SESSION_EXPIRED),
        ("not-a-jwt", AuditReason.INVALID_SESSION),
    ],
)
async def test_refresh_unreadable_token_records_failure_without_target(
    service: AuthService, audit_service: AsyncMock, refresh_token: str | None, reason: AuditReason
) -> None:
    with pytest.raises((SessionExpiredError, SessionTokenInvalidError)):
        await service.refresh(refresh_token, _CLIENT)

    audit_service.record.assert_awaited_once_with(_refresh_failure_entry(reason, None))


async def test_refresh_unknown_account_records_invalid_session_without_target(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = None

    with pytest.raises(SessionTokenInvalidError):
        await service.refresh(_refresh_token(), _CLIENT)

    audit_service.record.assert_awaited_once_with(
        _refresh_failure_entry(AuditReason.INVALID_SESSION, None)
    )


@pytest.mark.parametrize(
    ("stored", "is_active", "is_replaced", "reason"),
    [
        # 로그아웃해서 비었다.
        ("", True, True, AuditReason.SESSION_EXPIRED),
        # 다른 곳의 로그인이나 다른 탭의 갱신으로 바뀌었다.
        ("other", True, True, AuditReason.SESSION_REPLACED),
        ("current", False, True, AuditReason.ACCOUNT_STOPPED),
        # 확인한 뒤 저장하기 전에 다른 요청이 먼저 바꿨다.
        ("current", True, False, AuditReason.SESSION_REPLACED),
    ],
)
async def test_refresh_known_account_failure_records_reason_with_target(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    stored: str,
    is_active: bool,
    is_replaced: bool,
    reason: AuditReason,
) -> None:
    current = _refresh_token()
    stored_hash = {"": "", "other": "a" * 64, "current": hash_token(current)}[stored]
    _with_session_account(account_service, stored_hash, is_active=is_active)
    account_service.replace_refresh_token.return_value = is_replaced

    with pytest.raises((SessionExpiredError, SessionReplacedError, RefreshAccountStoppedError)):
        await service.refresh(current, _CLIENT)

    audit_service.record.assert_awaited_once_with(_refresh_failure_entry(reason, "5"))


_LOCKED_UNTIL = datetime(2026, 12, 14, 1, 30, tzinfo=UTC)
_IP_LOCK = LoginLockState(
    scope=LoginLockScope.EMAIL_AND_IP, locked_until=_LOCKED_UNTIL, retry_after_minutes=7
)
_EMAIL_LOCK = LoginLockState(
    scope=LoginLockScope.EMAIL, locked_until=_LOCKED_UNTIL, retry_after_minutes=30
)
_CONSECUTIVE_LOCK = LoginLockState(
    scope=LoginLockScope.CONSECUTIVE_FAILURES, locked_until=None, retry_after_minutes=None
)


def _recorded(audit_service: AsyncMock) -> list[AuditEntry]:
    return [call.args[0] for call in audit_service.record.await_args_list]


@pytest.mark.parametrize(
    ("lock", "error", "reason"),
    [
        (_IP_LOCK, LoginLockedError, AuditReason.LOCKED),
        (_EMAIL_LOCK, LoginLockedError, AuditReason.LOCKED),
        (_CONSECUTIVE_LOCK, AccountLockedError, AuditReason.CONSECUTIVE_FAILURES),
    ],
)
async def test_login_locked_email_rejects_without_checking_password(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
    lock: LoginLockState,
    error: type[Exception],
    reason: AuditReason,
) -> None:
    login_lock_service.get_lock.return_value = lock
    account_service.get_account_id_by_email.return_value = 5

    with pytest.raises(error):
        await service.login(_request(), _CLIENT)

    login_lock_service.get_lock.assert_awaited_once_with("kim@kindoc.care", "203.0.113.7")
    account_service.verify_login.assert_not_awaited()
    login_lock_service.record_failure.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.LOGIN_REJECTED,
            actor=ANONYMOUS_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            reason=reason,
            login_email="kim@kindoc.care",
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    )


async def test_login_locked_unknown_email_records_without_target(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
) -> None:
    login_lock_service.get_lock.return_value = _IP_LOCK
    account_service.get_account_id_by_email.return_value = None

    with pytest.raises(LoginLockedError) as caught:
        await service.login(_request(), _CLIENT)

    assert caught.value.details == [{"retryAfterMinutes": 7}]
    assert _recorded(audit_service)[0].target_id is None


@pytest.mark.parametrize(
    ("check", "account_id"),
    [
        (LoginCheck(outcome=LoginCheckOutcome.UNKNOWN_EMAIL), None),
        (LoginCheck(outcome=LoginCheckOutcome.WRONG_CREDENTIAL, account_id=5), 5),
    ],
)
async def test_login_failed_check_counts_failure_and_keeps_failures(
    service: AuthService,
    account_service: AsyncMock,
    login_lock_service: AsyncMock,
    check: LoginCheck,
    account_id: int | None,
) -> None:
    account_service.verify_login.return_value = check

    with pytest.raises(LoginFailedError):
        await service.login(_request(), _CLIENT)

    login_lock_service.record_failure.assert_awaited_once_with(
        "kim@kindoc.care", account_id, "203.0.113.7"
    )
    login_lock_service.clear_failures.assert_not_awaited()


@pytest.mark.parametrize(
    ("lock", "error", "reason", "locked_until"),
    [
        (_IP_LOCK, LoginLockedError, AuditReason.EMAIL_AND_IP, "2026-12-14T01:30:00+00:00"),
        (_EMAIL_LOCK, LoginLockedError, AuditReason.EMAIL, "2026-12-14T01:30:00+00:00"),
        (_CONSECUTIVE_LOCK, AccountLockedError, AuditReason.CONSECUTIVE_FAILURES, None),
    ],
)
async def test_login_failure_reaching_limit_records_failure_and_lock(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
    lock: LoginLockState,
    error: type[Exception],
    reason: AuditReason,
    locked_until: str | None,
) -> None:
    account_service.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.WRONG_CREDENTIAL, account_id=5
    )
    login_lock_service.record_failure.return_value = lock

    with pytest.raises(error):
        await service.login(_request(), _CLIENT)

    failed, locked = _recorded(audit_service)
    assert (failed.action, failed.reason) == (
        AuditAction.LOGIN_FAILED,
        AuditReason.WRONG_CREDENTIAL,
    )
    assert locked == AuditEntry(
        action=AuditAction.LOGIN_LOCKED,
        actor=ANONYMOUS_ACTOR,
        target_type=AuditTargetType.ACCOUNT,
        target_id="5",
        reason=reason,
        after_value={"locked_until": locked_until},
        login_email="kim@kindoc.care",
        ip_address="203.0.113.7",
        user_agent="Mozilla/5.0",
    )


async def test_login_valid_credentials_clears_failures(
    service: AuthService, login_lock_service: AsyncMock
) -> None:
    await service.login(_request(), _CLIENT)

    login_lock_service.clear_failures.assert_awaited_once_with("kim@kindoc.care")


async def test_login_stopped_account_clears_failures(
    service: AuthService, account_service: AsyncMock, login_lock_service: AsyncMock
) -> None:
    # 비밀번호는 맞았다.
    account_service.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.STOPPED, account_id=5
    )

    with pytest.raises(AccountStoppedError):
        await service.login(_request(), _CLIENT)

    login_lock_service.record_failure.assert_not_awaited()
    login_lock_service.clear_failures.assert_awaited_once_with("kim@kindoc.care")


async def test_login_duplicate_session_clears_failures(
    service: AuthService, account_service: AsyncMock, login_lock_service: AsyncMock
) -> None:
    _with_active_session(account_service)

    with pytest.raises(DuplicateSessionError):
        await service.login(_request(), _CLIENT)

    login_lock_service.clear_failures.assert_awaited_once_with("kim@kindoc.care")


_CURRENT_ACCOUNT = CurrentAccount(
    id=5,
    user_key=_USER_KEY,
    name="김담당",
    account_role=AccountRole.USER,
    center_id=7,
    is_account_manager=False,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)
_NEW_PASSWORD = "NewPassword2@"  # pragma: allowlist secret (테스트 전용 값)


def _password_change_request() -> PasswordChangeRequest:
    return PasswordChangeRequest.model_validate(
        {"current_password": PASSWORD, "new_password": _NEW_PASSWORD}, by_name=True
    )


def _with_password_check(
    account_service: AsyncMock,
    outcome: PasswordChangeOutcome,
    *,
    was_change_required: bool = False,
) -> None:
    account_service.check_password_change.return_value = PasswordChangeCheck(
        outcome=outcome, was_change_required=was_change_required
    )


async def test_change_password_valid_saves_new_password_with_new_refresh_token(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_password_check(account_service, PasswordChangeOutcome.PASSED)

    result = await service.change_password(_CURRENT_ACCOUNT, _password_change_request(), _CLIENT)

    # 현재 비밀번호를 포함한 최근 3개(설정 기본값)와 비교한다.
    account_service.check_password_change.assert_awaited_once_with(
        5, PASSWORD, _NEW_PASSWORD, history_count=3
    )
    call = account_service.change_password.await_args
    assert call.args == (5, _NEW_PASSWORD)
    assert call.kwargs["history_count"] == 3
    assert call.kwargs["refresh_token_hash"] == hash_token(result.refresh_token)
    assert call.kwargs["refresh_token_expires_at"] == result.response.refresh_token_expires_at


async def test_change_password_valid_issues_login_tokens(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_password_check(account_service, PasswordChangeOutcome.PASSED)
    before = datetime.now(UTC).replace(microsecond=0)

    result = await service.change_password(_CURRENT_ACCOUNT, _password_change_request(), _CLIENT)

    access = decode_access_token(result.response.access_token, _JWT_SECRET)
    refresh = decode_refresh_token(result.refresh_token, _JWT_SECRET)
    assert (access.user_key, refresh.user_key) == (_USER_KEY, _USER_KEY)
    # 액세스 토큰에는 새 리프레시 토큰의 해시가 들어가 이전 토큰과 묶이지 않는다.
    assert access.refresh_token_hash == hash_token(result.refresh_token)
    expires_at = result.response.access_token_expires_at
    assert expires_at == result.response.refresh_token_expires_at
    assert before + timedelta(seconds=3600) <= expires_at
    assert result.refresh_cookie_max_age == 3600
    assert (result.response.name, result.response.account_role) == ("김담당", AccountRole.USER)


@pytest.mark.parametrize(
    ("was_change_required", "reason"),
    [(False, None), (True, AuditReason.REQUIRED_CHANGE)],
)
async def test_change_password_valid_records_credential_changed(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    was_change_required: bool,
    reason: AuditReason | None,
) -> None:
    _with_password_check(
        account_service, PasswordChangeOutcome.PASSED, was_change_required=was_change_required
    )

    await service.change_password(_CURRENT_ACCOUNT, _password_change_request(), _CLIENT)

    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.CREDENTIAL_CHANGED,
            actor=_USER_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            reason=reason,
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    )


@pytest.mark.parametrize(
    ("outcome", "error", "reason"),
    [
        (
            PasswordChangeOutcome.WRONG_CREDENTIAL,
            CurrentPasswordMismatchError,
            AuditReason.WRONG_CREDENTIAL,
        ),
        (
            PasswordChangeOutcome.CREDENTIAL_REUSED,
            PasswordReusedError,
            AuditReason.CREDENTIAL_REUSED,
        ),
    ],
)
async def test_change_password_failed_check_records_failure_and_raises(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
    outcome: PasswordChangeOutcome,
    error: type[Exception],
    reason: AuditReason,
) -> None:
    _with_password_check(account_service, outcome, was_change_required=True)

    with pytest.raises(error):
        await service.change_password(_CURRENT_ACCOUNT, _password_change_request(), _CLIENT)

    account_service.change_password.assert_not_awaited()
    # 로그인한 본인의 실패라 로그인 잠금에는 세지 않는다.
    login_lock_service.record_failure.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.CREDENTIAL_CHANGE_FAILED,
            actor=_USER_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            reason=reason,
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    )


async def test_change_password_history_count_setting_is_used(
    account_service: AsyncMock, audit_service: AsyncMock, login_lock_service: AsyncMock
) -> None:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_JWT_SECRET),
        innerpink_base_url="http://innerpink.invalid",
        innerpink_api_key=SecretStr("unit-test-only-innerpink-key"),  # pragma: allowlist secret
        ai_callback_api_key=SecretStr(
            "unit-test-only-ai-callback-key-" + "0" * 40
        ),  # pragma: allowlist secret
        ai_user_key_secret=SecretStr(
            "unit-test-only-ai-user-key-secret-" + "0" * 40
        ),  # pragma: allowlist secret
        innerpink_preview_jwt_private_key=SecretStr(TEST_PREVIEW_PRIVATE_KEY),
        totp_encryption_key=SecretStr(TEST_TOTP_ENCRYPTION_KEY),
        password_history_count=5,
    )
    service = AuthService(account_service, audit_service, login_lock_service, settings)
    _with_password_check(account_service, PasswordChangeOutcome.PASSED)

    await service.change_password(_CURRENT_ACCOUNT, _password_change_request(), _CLIENT)

    assert account_service.check_password_change.await_args.kwargs["history_count"] == 5
    assert account_service.change_password.await_args.kwargs["history_count"] == 5


async def test_authenticate_change_required_account_returns_change_required(
    service: AuthService, account_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = build_session_account(
        user_key=_USER_KEY, is_password_change_required=True
    )

    account = await service.authenticate(_access_token(), _CLIENT)

    assert account.is_password_change_required is True


def test_ensure_password_changed_change_required_raises_password_change_required(
    service: AuthService,
) -> None:
    account = _CURRENT_ACCOUNT.model_copy(update={"is_password_change_required": True})

    with pytest.raises(PasswordChangeRequiredError):
        service.ensure_password_changed(account)


def test_ensure_password_changed_not_required_passes(service: AuthService) -> None:
    service.ensure_password_changed(_CURRENT_ACCOUNT)


@pytest.mark.parametrize("is_password_change_required", [False, True])
async def test_login_valid_credentials_returns_change_required(
    service: AuthService, account_service: AsyncMock, is_password_change_required: bool
) -> None:
    check: LoginCheck = account_service.verify_login.return_value
    assert check.account is not None
    account = check.account.model_copy(
        update={"is_password_change_required": is_password_change_required}
    )
    account_service.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.PASSED, account_id=5, account=account
    )

    result = await service.login(_request(), _CLIENT)

    assert result.response.is_password_change_required is is_password_change_required


async def test_change_password_change_required_returns_not_required(
    service: AuthService, account_service: AsyncMock
) -> None:
    _with_password_check(account_service, PasswordChangeOutcome.PASSED, was_change_required=True)
    account = _CURRENT_ACCOUNT.model_copy(update={"is_password_change_required": True})

    result = await service.change_password(account, _password_change_request(), _CLIENT)

    assert result.response.is_password_change_required is False


async def test_login_inactive_account_clears_failures(
    service: AuthService, account_service: AsyncMock, login_lock_service: AsyncMock
) -> None:
    # 비밀번호는 맞았다.
    account_service.verify_login.return_value = LoginCheck(
        outcome=LoginCheckOutcome.INACTIVE, account_id=5
    )

    with pytest.raises(AccountInactiveError):
        await service.login(_request(), _CLIENT)

    login_lock_service.record_failure.assert_not_awaited()
    login_lock_service.clear_failures.assert_awaited_once_with("kim@kindoc.care")


async def test_refresh_inactive_account_raises_inactive_and_records(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current), is_inactive=True)

    with pytest.raises(RefreshAccountInactiveError):
        await service.refresh(current, _CLIENT)

    account_service.replace_refresh_token.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(
        _refresh_failure_entry(AuditReason.ACCOUNT_INACTIVE, "5")
    )


async def test_refresh_stopped_and_inactive_account_raises_stopped(
    service: AuthService, account_service: AsyncMock
) -> None:
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current), is_active=False, is_inactive=True)

    with pytest.raises(RefreshAccountStoppedError):
        await service.refresh(current, _CLIENT)


async def test_refresh_other_stored_hash_inactive_raises_session_replaced(
    service: AuthService, account_service: AsyncMock
) -> None:
    # 맞는 리프레시 토큰을 가진 사람에게만 계정 상태를 알린다.
    _with_session_account(account_service, "a" * 64, is_inactive=True)

    with pytest.raises(SessionReplacedError):
        await service.refresh(_refresh_token(), _CLIENT)


async def test_authenticate_inactive_account_returns_current_account(
    service: AuthService, account_service: AsyncMock
) -> None:
    # 로그인 뒤 요청은 미사용으로 막지 않는다.
    account_service.get_session_account.return_value = build_session_account(
        user_key=_USER_KEY, is_inactive=True
    )

    account = await service.authenticate(_access_token(), _CLIENT)

    assert account.id == 5


async def test_login_and_refresh_pass_inactive_days_setting(
    account_service: AsyncMock, audit_service: AsyncMock, login_lock_service: AsyncMock
) -> None:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_JWT_SECRET),
        innerpink_base_url="http://innerpink.invalid",
        innerpink_api_key=SecretStr("unit-test-only-innerpink-key"),  # pragma: allowlist secret
        ai_callback_api_key=SecretStr(
            "unit-test-only-ai-callback-key-" + "0" * 40
        ),  # pragma: allowlist secret
        ai_user_key_secret=SecretStr(
            "unit-test-only-ai-user-key-secret-" + "0" * 40
        ),  # pragma: allowlist secret
        innerpink_preview_jwt_private_key=SecretStr(TEST_PREVIEW_PRIVATE_KEY),
        totp_encryption_key=SecretStr(TEST_TOTP_ENCRYPTION_KEY),
        account_inactive_days=30,
    )
    service = AuthService(account_service, audit_service, login_lock_service, settings)
    current = _refresh_token()
    _with_session_account(account_service, hash_token(current))

    await service.login(_request(), _CLIENT)
    await service.refresh(current, _CLIENT)

    assert account_service.verify_login.await_args.kwargs["inactive_days"] == 30
    assert account_service.get_session_account.await_args.kwargs["inactive_days"] == 30


def _admin(*, is_account_manager: bool) -> CurrentAccount:
    return CurrentAccount(
        id=5,
        user_key=_USER_KEY,
        name="홍길동",
        account_role=AccountRole.ADMIN,
        center_id=None,
        is_account_manager=is_account_manager,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )


def test_ensure_account_manager_without_permission_raises_manager_required(
    service: AuthService,
) -> None:
    with pytest.raises(AccountManagerRequiredError):
        service.ensure_account_manager(_admin(is_account_manager=False))


def test_ensure_account_manager_with_permission_passes(service: AuthService) -> None:
    service.ensure_account_manager(_admin(is_account_manager=True))


async def test_restore_valid_token_issues_access_token_ending_with_refresh_token(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    current = _refresh_token(expires_in=timedelta(minutes=10))
    _with_session_account(account_service, hash_token(current))

    response = await service.restore(current, _CLIENT)

    # 로그인을 늘리지 않는다: 새 액세스 토큰도 지금 리프레시 토큰과 같은 시각에 끝난다.
    refresh = decode_refresh_token(current, _JWT_SECRET)
    access = decode_access_token(response.access_token, _JWT_SECRET)
    assert access.expires_at == refresh.expires_at
    assert response.access_token_expires_at == refresh.expires_at
    assert response.refresh_token_expires_at == refresh.expires_at
    # 리프레시 토큰은 바꾸지 않으므로 지금 토큰의 해시를 담는다.
    assert access.refresh_token_hash == hash_token(current)
    account_service.get_session_account.assert_awaited_once_with(_USER_KEY, inactive_days=90)
    account_service.replace_refresh_token.assert_not_awaited()
    account_service.record_login.assert_not_awaited()
    audit_service.record.assert_not_awaited()


@pytest.mark.parametrize(
    ("refresh_token", "reason", "error"),
    [
        (None, AuditReason.SESSION_EXPIRED, SessionExpiredError),
        (
            _refresh_token(expires_in=timedelta(seconds=-1)),
            AuditReason.SESSION_EXPIRED,
            SessionExpiredError,
        ),
        ("not-a-jwt", AuditReason.INVALID_SESSION, SessionTokenInvalidError),
    ],
)
async def test_restore_unreadable_token_raises_and_records_without_target(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    refresh_token: str | None,
    reason: AuditReason,
    error: type[Exception],
) -> None:
    with pytest.raises(error):
        await service.restore(refresh_token, _CLIENT)

    account_service.get_session_account.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(_refresh_failure_entry(reason, None))


async def test_restore_unknown_account_raises_invalid_token(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    account_service.get_session_account.return_value = None

    with pytest.raises(SessionTokenInvalidError):
        await service.restore(_refresh_token(), _CLIENT)

    audit_service.record.assert_awaited_once_with(
        _refresh_failure_entry(AuditReason.INVALID_SESSION, None)
    )


@pytest.mark.parametrize(
    ("stored", "is_active", "is_inactive", "reason", "error"),
    [
        ("", True, False, AuditReason.SESSION_EXPIRED, SessionExpiredError),
        ("other", True, False, AuditReason.SESSION_REPLACED, SessionReplacedError),
        ("current", False, False, AuditReason.ACCOUNT_STOPPED, RefreshAccountStoppedError),
        ("current", True, True, AuditReason.ACCOUNT_INACTIVE, RefreshAccountInactiveError),
    ],
)
async def test_restore_known_account_failure_raises_and_records_reason_with_target(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    stored: str,
    is_active: bool,
    is_inactive: bool,
    reason: AuditReason,
    error: type[Exception],
) -> None:
    current = _refresh_token()
    stored_hash = {"": "", "other": "a" * 64, "current": hash_token(current)}[stored]
    _with_session_account(
        account_service, stored_hash, is_active=is_active, is_inactive=is_inactive
    )

    with pytest.raises(error):
        await service.restore(current, _CLIENT)

    audit_service.record.assert_awaited_once_with(_refresh_failure_entry(reason, "5"))


def _totp_confirm_request(secret: str) -> TotpConfirmRequest:
    return TotpConfirmRequest.model_validate(
        {"secret": secret, "code": pyotp.TOTP(secret).now()}, by_name=True
    )


@pytest.mark.parametrize(("is_totp_setup_required", "is_blocked"), [(True, True), (False, False)])
def test_ensure_totp_set_up_blocks_only_setup_required(
    service: AuthService, is_totp_setup_required: bool, is_blocked: bool
) -> None:
    account = _CURRENT_ACCOUNT.model_copy(update={"is_totp_setup_required": is_totp_setup_required})

    if is_blocked:
        with pytest.raises(TotpSetupRequiredError):
            service.ensure_totp_set_up(account)
    else:
        service.ensure_totp_set_up(account)


async def test_confirm_totp_registration_lost_race_raises_already_registered(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    # 확인한 뒤 저장하기 전에 같은 계정의 다른 등록이 먼저 들어갔다.
    account_service.register_totp.return_value = False
    secret = pyotp.random_base32(length=32)

    with pytest.raises(TotpAlreadyRegisteredError):
        await service.confirm_totp(_CURRENT_ACCOUNT, _totp_confirm_request(secret), _CLIENT)

    audit_service.record.assert_not_awaited()


async def test_confirm_totp_valid_code_saves_encrypted_secret_and_records(
    service: AuthService, account_service: AsyncMock, audit_service: AsyncMock
) -> None:
    account_service.register_totp.return_value = True
    secret = pyotp.random_base32(length=32)

    await service.confirm_totp(_CURRENT_ACCOUNT, _totp_confirm_request(secret), _CLIENT)

    data = account_service.register_totp.await_args.args[0]
    assert data.account_id == 5
    assert decrypt_text(data.totp_secret_encrypted, TEST_TOTP_ENCRYPTION_KEY) == secret
    entry = audit_service.record.await_args.args[0]
    assert (entry.action, entry.target_type, entry.target_id) == (
        AuditAction.TOTP_REGISTERED,
        AuditTargetType.ACCOUNT,
        "5",
    )
    assert (entry.actor.account_id, entry.ip_address) == (5, "203.0.113.7")


def _registered_login(
    account_service: AsyncMock, secret: str, *, last_used_step: int | None
) -> None:
    """2차 인증을 등록한 계정으로 비밀번호 확인을 통과하게 한다."""
    check = account_service.verify_login.return_value
    account_service.verify_login.return_value = check.__class__(
        outcome=check.outcome,
        account_id=check.account_id,
        account=check.account.model_copy(update={"is_totp_registered": True}),
    )
    account_service.get_totp_credential.return_value = TotpCredential(
        totp_secret_encrypted=encrypt_text(secret, TEST_TOTP_ENCRYPTION_KEY),
        last_used_step=last_used_step,
    )


def _request_with_code(code: str) -> LoginRequest:
    return LoginRequest.model_validate(
        {"email": "kim@kindoc.care", "password": PASSWORD, "totp_code": code}, by_name=True
    )


async def test_login_code_used_concurrently_raises_totp_invalid_reused(
    service: AuthService,
    account_service: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
) -> None:
    # 확인한 뒤 저장하기 전에 같은 번호로 들어온 다른 로그인이 먼저 저장됐다.
    secret = pyotp.random_base32(length=32)
    _registered_login(account_service, secret, last_used_step=None)
    account_service.record_totp_use.return_value = False

    with pytest.raises(TotpInvalidError):
        await service.login(_request_with_code(pyotp.TOTP(secret).now()), _CLIENT)

    login_lock_service.record_failure.assert_awaited_once()
    actions = [call.args[0].action for call in audit_service.record.await_args_list]
    assert actions == [AuditAction.TOTP_FAILED]
    assert audit_service.record.await_args.args[0].reason == AuditReason.TOTP_REUSED


async def test_login_totp_reset_after_password_check_raises_login_failed(
    service: AuthService, account_service: AsyncMock, login_lock_service: AsyncMock
) -> None:
    # 비밀번호 확인과 비밀값 조회 사이에 다른 관리자가 2차 인증을 재설정했다.
    secret = pyotp.random_base32(length=32)
    _registered_login(account_service, secret, last_used_step=None)
    account_service.get_totp_credential.return_value = None

    with pytest.raises(LoginFailedError):
        await service.login(_request_with_code(pyotp.TOTP(secret).now()), _CLIENT)

    login_lock_service.record_failure.assert_not_awaited()
    account_service.record_login.assert_not_awaited()
