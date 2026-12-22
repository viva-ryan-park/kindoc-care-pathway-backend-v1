"""AccountService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Self
from unittest.mock import AsyncMock
from uuid import UUID

import bcrypt
import pytest
from fastapi_pagination import Page
from pydantic import SecretStr, ValidationError
from pytest_mock import MockerFixture
from tortoise.exceptions import IntegrityError

from app.accounts.exceptions import (
    AccountEmailDuplicatedError,
    AccountNotFoundError,
    AccountNotManagerError,
    AccountPasswordReusedError,
    OwnAccountChangeNotAllowedError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import (
    AccountCreateData,
    AccountCreateRequest,
    AccountListQuery,
    AccountLoginBlockFilter,
    AccountLoginRecord,
    AccountPasswordResetRequest,
    AccountStatusUpdateRequest,
    AccountUpdateRequest,
    LoginCheck,
    LoginCheckOutcome,
    PasswordChangeCheck,
    PasswordChangeOutcome,
    PasswordUpdateData,
    TotpCredential,
)
from app.accounts.service import AccountService
from app.audit_logs.schemas import SYSTEM_ACTOR, AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.exceptions import CenterCodeNotFoundError, CenterNotOperatingError
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings
from app.db.models import Account
from app.enums.accounts import AccessService, AccountRole
from app.enums.audit_logs import AuditAction, AuditReason, AuditTargetType
from app.lib.passwords import verify_password
from app.login_locks.service import LoginLockService
from tests.factories.accounts import PASSWORD, build_account
from tests.factories.checkup_centers import build_checkup_center
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

# 미사용 차단 기간 (설정 기본값과 같다)
_INACTIVE_DAYS = 90


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(AccountRepository, instance=True)
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.accounts.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    # 병원코드 "H7" 은 센터 번호 7 로 찾아진다고 둔다.
    mock.get_center_id_by_code.side_effect = lambda code: int(code.removeprefix("H"))
    return mock


@pytest.fixture
def login_lock_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(LoginLockService, instance=True)
    mock.find_locked_emails.return_value = set()
    return mock


@pytest.fixture
def service(
    repository: AsyncMock,
    audit_service: AsyncMock,
    center_service: AsyncMock,
    login_lock_service: AsyncMock,
) -> AccountService:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr("unit-test-only-jwt-secret-for-account-service-" + "0" * 30),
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
        account_inactive_days=_INACTIVE_DAYS,
    )
    return AccountService(repository, audit_service, center_service, login_lock_service, settings)


def _create_request() -> AccountCreateRequest:
    return AccountCreateRequest.model_validate(
        {
            "email": "kim@kindoc.care",
            "password": PASSWORD,
            "name": "김담당",
            "phone_number": "010-1234-5678",
            "account_role": AccountRole.USER,
            "center_code": "H7",
        },
        by_name=True,
    )


async def test_create_account_valid_request_saves_hashed_password_and_active(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(_create_request(), SYSTEM_ACTOR, is_password_change_required=False)

    data: AccountCreateData = repository.create_account.await_args.args[0]
    assert (data.email, data.name, data.phone_number) == (
        "kim@kindoc.care",
        "김담당",
        "010-1234-5678",
    )
    assert (data.account_role, data.center_id) == (AccountRole.USER, 7)
    assert data.is_active is True
    assert data.is_account_manager is False
    assert data.access_service == AccessService.PATHWAY
    assert data.is_password_change_required is False
    assert data.password_hash != PASSWORD
    assert verify_password(PASSWORD, data.password_hash)


async def test_create_account_valid_request_returns_response_without_password(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5, email="kim@kindoc.care")

    response = await service.create_account(
        _create_request(), SYSTEM_ACTOR, is_password_change_required=False
    )

    assert (response.id, response.email) == (5, "kim@kindoc.care")
    assert "password_hash" not in response.model_dump(by_alias=False)


async def test_create_account_duplicated_email_raises_duplicated_error(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.create_account.side_effect = IntegrityError("Duplicate entry")

    with pytest.raises(AccountEmailDuplicatedError):
        await service.create_account(
            _create_request(),
            SYSTEM_ACTOR,
            is_password_change_required=False,
        )

    audit_service.record.assert_not_awaited()


async def test_create_account_valid_request_saves_uuid_user_key_without_prefix(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(_create_request(), SYSTEM_ACTOR, is_password_change_required=False)
    await service.create_account(_create_request(), SYSTEM_ACTOR, is_password_change_required=False)

    first, second = (call.args[0].user_key for call in repository.create_account.await_args_list)
    # 접두어 없이 UUID 문자열 그대로다. UUID 가 아니면 UUID() 가 ValueError 를 낸다.
    assert str(UUID(first)) == first
    assert first != second


async def test_verify_login_valid_credentials_returns_passed_with_account(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(
        id=5, name="김담당", account_role=AccountRole.USER, center=build_checkup_center(id=7)
    )

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=_INACTIVE_DAYS)

    repository.get_account_by_email.assert_awaited_once_with("kim@kindoc.care")
    assert (check.outcome, check.account_id) == (LoginCheckOutcome.PASSED, 5)
    account = check.account
    assert account is not None
    assert (account.id, account.user_key, account.name, account.account_role) == (
        5,
        "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
        "김담당",
        AccountRole.USER,
    )
    assert account.center_id == 7
    assert account.has_active_session is False


async def test_verify_login_unknown_email_returns_unknown_email(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = None

    check = await service.verify_login("nobody@kindoc.care", PASSWORD, inactive_days=_INACTIVE_DAYS)

    assert check == LoginCheck(outcome=LoginCheckOutcome.UNKNOWN_EMAIL)


async def test_verify_login_wrong_password_returns_wrong_credential_with_account_id(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(id=5)

    check = await service.verify_login(
        "kim@kindoc.care",
        "wrong-password",  # pragma: allowlist secret
        inactive_days=_INACTIVE_DAYS,
    )

    assert check == LoginCheck(outcome=LoginCheckOutcome.WRONG_CREDENTIAL, account_id=5)


async def test_verify_login_stopped_account_with_right_password_returns_stopped(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(id=5, is_active=False)

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=_INACTIVE_DAYS)

    assert check == LoginCheck(outcome=LoginCheckOutcome.STOPPED, account_id=5)


async def test_verify_login_stopped_account_with_wrong_password_returns_wrong_credential(
    service: AccountService, repository: AsyncMock
) -> None:
    # 틀린 비밀번호로는 계정이 사용 중지인지 알 수 없어야 한다.
    repository.get_account_by_email.return_value = build_account(id=5, is_active=False)

    check = await service.verify_login(
        "kim@kindoc.care",
        "wrong-password",  # pragma: allowlist secret
        inactive_days=_INACTIVE_DAYS,
    )

    assert check.outcome == LoginCheckOutcome.WRONG_CREDENTIAL


async def test_record_login_valid_record_passes_to_repository(
    service: AccountService, repository: AsyncMock
) -> None:
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    expires_at = visited_at + timedelta(hours=1)

    await service.record_login(
        5,
        refresh_token_hash="a" * 64,
        refresh_token_expires_at=expires_at,
        visited_at=visited_at,
        ip_address="203.0.113.7",
        user_agent="Mozilla/5.0",
    )

    repository.update_login.assert_awaited_once_with(
        5,
        AccountLoginRecord(
            refresh_token_hash="a" * 64,
            refresh_token_expires_at=expires_at,
            visited_at=visited_at,
            ip_address="203.0.113.7",
            user_agent="Mozilla/5.0",
        ),
    )


@pytest.mark.parametrize(
    ("refresh_token_hash", "expires_in", "expected"),
    [
        ("a" * 64, timedelta(minutes=30), True),
        # 토큰이 이미 끝났다.
        ("a" * 64, timedelta(minutes=-1), False),
        # 로그아웃 등으로 해시가 비었다.
        ("", timedelta(minutes=30), False),
        ("a" * 64, None, False),
    ],
)
async def test_verify_login_refresh_token_state_sets_has_active_session(
    service: AccountService,
    repository: AsyncMock,
    refresh_token_hash: str,
    expires_in: timedelta | None,
    expected: bool,
) -> None:
    expires_at = datetime.now(UTC) + expires_in if expires_in is not None else None
    repository.get_account_by_email.return_value = build_account(
        refresh_token_hash=refresh_token_hash, refresh_token_expires_at=expires_at
    )

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=_INACTIVE_DAYS)

    assert check.account is not None
    assert check.account.has_active_session is expected


async def test_get_session_account_known_user_key_returns_hash_and_state(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_user_key.return_value = build_account(
        id=5, refresh_token_hash="a" * 64, is_active=False
    )

    account = await service.get_session_account(
        "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f", inactive_days=_INACTIVE_DAYS
    )

    assert account is not None
    assert (account.id, account.refresh_token_hash, account.is_active) == (5, "a" * 64, False)


async def test_get_session_account_unknown_user_key_returns_none(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_user_key.return_value = None

    assert await service.get_session_account("unknown", inactive_days=_INACTIVE_DAYS) is None


async def test_replace_refresh_token_returns_repository_result(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.update_refresh_token.return_value = False
    expires_at = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)

    is_replaced = await service.replace_refresh_token(
        5, current_hash="a" * 64, new_hash="b" * 64, new_expires_at=expires_at
    )

    assert is_replaced is False
    repository.update_refresh_token.assert_awaited_once_with(
        5, current_hash="a" * 64, new_hash="b" * 64, new_expires_at=expires_at
    )


async def test_record_visit_valid_values_passes_to_repository(
    service: AccountService, repository: AsyncMock
) -> None:
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)

    await service.record_visit(
        5, visited_at=visited_at, ip_address="203.0.113.7", user_agent="Mozilla/5.0"
    )

    repository.update_last_visit.assert_awaited_once_with(
        5, visited_at=visited_at, ip_address="203.0.113.7", user_agent="Mozilla/5.0"
    )


async def test_get_session_account_known_user_key_returns_name_type_and_center(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_user_key.return_value = build_account(
        id=5, name="김담당", account_role=AccountRole.USER, center=build_checkup_center(id=7)
    )

    account = await service.get_session_account(
        "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f", inactive_days=_INACTIVE_DAYS
    )

    assert account is not None
    assert (account.name, account.account_role, account.center_id) == (
        "김담당",
        AccountRole.USER,
        7,
    )


async def test_clear_refresh_token_passes_to_repository(
    service: AccountService, repository: AsyncMock
) -> None:
    await service.clear_refresh_token(5)

    repository.clear_refresh_token.assert_awaited_once_with(5)


async def test_list_accounts_query_passes_filters_and_returns_items(
    service: AccountService, repository: AsyncMock
) -> None:
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    account = build_account(
        id=5,
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center=build_checkup_center(id=7),
    )
    account.last_visit_at = visited_at
    repository.find_accounts_paged.return_value = Page[Account](
        items=[account], page=2, size=10, total=11, pages=2
    )
    query = AccountListQuery.model_validate(
        {
            "search": "김",
            "center_id": 7,
            "account_role": AccountRole.USER,
            "access_service": AccessService.PATHWAY,
            "is_active": True,
            "page": 2,
            "size": 10,
        },
        by_name=True,
    )

    result = await service.list_accounts(query)

    repository.find_accounts_paged.assert_awaited_once_with(
        query,
        search="김",
        center_id=7,
        account_role=AccountRole.USER,
        access_service=AccessService.PATHWAY,
        is_active=True,
        is_account_manager=None,
        login_block=None,
    )
    assert result.model_dump(by_alias=False) == {
        "items": [
            {
                "id": 5,
                "user_key": account.user_key,
                "account_role": AccountRole.USER,
                "access_service": AccessService.PATHWAY,
                "center": {"id": 7, "name": "KMI 강남", "code": "H00007"},
                "name": "홍길동",
                "email": "kim@kindoc.care",
                "last_visit_at": visited_at,
                "is_active": True,
                "is_account_manager": False,
                "is_locked": False,
                "is_inactive": False,
                "is_totp_registered": False,
            }
        ],
        "page_data": {"page": 2, "pages": 2, "size": 10, "total": 11},
    }


async def test_list_accounts_admin_returns_null_center_and_account_manager(
    service: AccountService, repository: AsyncMock
) -> None:
    account = build_account(id=1, account_role=AccountRole.ADMIN, is_account_manager=True)
    repository.find_accounts_paged.return_value = Page[Account](
        items=[account], page=1, size=50, total=1, pages=1
    )
    query = AccountListQuery()

    result = await service.list_accounts(query)

    repository.find_accounts_paged.assert_awaited_once_with(
        query,
        search=None,
        center_id=None,
        account_role=None,
        access_service=None,
        is_active=None,
        is_account_manager=None,
        login_block=None,
    )
    [item] = result.items
    assert (item.center, item.is_account_manager, item.last_visit_at) == (None, True, None)


async def test_get_account_known_id_returns_response(
    service: AccountService, repository: AsyncMock
) -> None:
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    account = build_account(
        id=5,
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center=build_checkup_center(id=7),
    )
    account.last_visit_at = visited_at
    repository.get_account.return_value = account

    response = await service.get_account(5)

    repository.get_account.assert_awaited_once_with(5)
    assert response.model_dump(by_alias=False) == {
        "id": 5,
        "user_key": account.user_key,
        "email": "kim@kindoc.care",
        "name": "홍길동",
        "account_role": AccountRole.USER,
        "access_service": AccessService.PATHWAY,
        "center": {"id": 7, "name": "KMI 강남", "code": "H00007"},
        "is_active": True,
        "is_account_manager": False,
        "is_password_change_required": False,
        "is_totp_registered": False,
        "is_totp_setup_required": False,
        "last_visit_at": visited_at,
    }


async def test_get_account_no_center_returns_null_center(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5, account_role=AccountRole.ADMIN)

    response = await service.get_account(5)

    assert response.center is None


async def test_get_account_detail_known_id_returns_all_shown_fields(
    service: AccountService, repository: AsyncMock
) -> None:
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    account = build_account(
        id=5,
        email="kim@kindoc.care",
        phone_number="010-1234-5678",
        account_role=AccountRole.USER,
        center=build_checkup_center(id=7),
        is_password_change_required=True,
    )
    account.last_visit_at = visited_at
    account.last_visit_ip_address = "198.51.100.9"
    account.last_visit_user_agent = "Chrome/1"
    repository.get_account.return_value = account

    response = await service.get_account_detail(5)

    repository.get_account.assert_awaited_once_with(5)
    assert response.model_dump(by_alias=False) == {
        "id": 5,
        "user_key": account.user_key,
        "account_role": AccountRole.USER,
        "access_service": AccessService.PATHWAY,
        "center": {"id": 7, "name": "KMI 강남", "code": "H00007"},
        "name": "홍길동",
        "email": "kim@kindoc.care",
        "phone_number": "010-1234-5678",
        "is_active": True,
        "is_account_manager": False,
        "is_password_change_required": True,
        "is_locked": False,
        "is_inactive": False,
        "is_totp_registered": False,
        "last_visit_at": visited_at,
        "last_visit_ip_address": "198.51.100.9",
        "last_visit_user_agent": "Chrome/1",
        "created_at": account.created_at,
        "updated_at": account.updated_at,
    }


async def test_get_account_detail_unknown_id_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.get_account_detail(5)


async def test_get_account_unknown_id_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.get_account(5)


async def test_create_account_valid_request_records_account_created(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(
        _create_request(),
        SYSTEM_ACTOR,
        reason=AuditReason.SERVER_COMMAND,
        is_password_change_required=False,
    )

    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.ACCOUNT_CREATED,
            actor=SYSTEM_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            reason=AuditReason.SERVER_COMMAND,
            # 비밀번호 해시·계정 키는 남기지 않는다.
            after_value={
                "email": "kim@kindoc.care",
                "name": "김담당",
                "phone_number": "010-1234-5678",
                "account_role": AccountRole.USER,
                "access_service": AccessService.PATHWAY,
                "center_id": 7,
                "is_account_manager": False,
                "is_active": True,
                "is_password_change_required": False,
            },
        )
    )


async def test_get_account_id_by_email_existing_returns_id(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(id=5)

    assert await service.get_account_id_by_email("kim@kindoc.care") == 5
    repository.get_account_by_email.assert_awaited_once_with("kim@kindoc.care")


async def test_get_account_id_by_email_unknown_returns_none(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = None

    assert await service.get_account_id_by_email("x@kindoc.care") is None


async def test_create_account_change_required_saves_change_required(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(_create_request(), SYSTEM_ACTOR, is_password_change_required=True)

    data: AccountCreateData = repository.create_account.await_args.args[0]
    assert data.is_password_change_required is True


async def test_create_account_admin_request_saves_manager_and_active_as_requested(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    request = AccountCreateRequest.model_validate(
        {
            "email": "admin@kindoc.care",
            "password": PASSWORD,
            "name": "홍관리",
            "account_role": AccountRole.ADMIN,
            "is_account_manager": True,
            "is_active": False,
        },
        by_name=True,
    )

    await service.create_account(request, SYSTEM_ACTOR, is_password_change_required=False)

    data: AccountCreateData = repository.create_account.await_args.args[0]
    assert (data.account_role, data.center_id) == (AccountRole.ADMIN, None)
    assert data.is_account_manager is True
    assert data.is_active is False


@pytest.mark.parametrize(
    "password",
    [
        "Short1!",  # 7자
        "Abcdefgh1!" + "a" * 55,  # 65자
        "abcdefgh!",  # 숫자 없음
        "12345678!",  # 영문 없음
        "Abcdefgh1",  # 특수문자 없음
        "Abcdefg1! ",  # 공백
        "Abcdefg1!한",  # 한글
    ],
)
def test_account_create_request_password_breaking_rule_raises_validation_error(
    password: str,
) -> None:
    with pytest.raises(ValidationError) as error:
        AccountCreateRequest.model_validate(
            {
                "email": "kim@kindoc.care",
                "password": password,
                "name": "김담당",
                "account_role": AccountRole.USER,
            },
            by_name=True,
        )

    assert [item["loc"] for item in error.value.errors()] == [("password",)]


# 최근 비밀번호 확인용. 테스트마다 bcrypt 비용을 낮춰(rounds=4) 해시를 만든다.
_NEW_PASSWORD = "NewPassword2@"  # pragma: allowlist secret (테스트 전용 값)
_OLD_PASSWORD = "OldPassword3#"  # pragma: allowlist secret (테스트 전용 값)


def _hash(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()


async def test_check_password_change_valid_passwords_returns_passed(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)
    repository.find_password_history_hashes.return_value = [_hash(_OLD_PASSWORD)]

    check = await service.check_password_change(5, PASSWORD, _NEW_PASSWORD, history_count=3)

    assert check == PasswordChangeCheck(
        outcome=PasswordChangeOutcome.PASSED, was_change_required=False
    )
    # 현재 비밀번호를 뺀 이전 비밀번호 2개만 본다.
    repository.find_password_history_hashes.assert_awaited_once_with(5, limit=2)


async def test_check_password_change_wrong_current_returns_wrong_credential(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5, is_password_change_required=True)

    check = await service.check_password_change(5, "Wrong1234!", _NEW_PASSWORD, history_count=3)

    assert check == PasswordChangeCheck(
        outcome=PasswordChangeOutcome.WRONG_CREDENTIAL, was_change_required=True
    )
    repository.find_password_history_hashes.assert_not_awaited()


async def test_check_password_change_same_as_current_returns_reused(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)
    repository.find_password_history_hashes.return_value = []

    check = await service.check_password_change(5, PASSWORD, PASSWORD, history_count=3)

    assert check.outcome is PasswordChangeOutcome.CREDENTIAL_REUSED


async def test_check_password_change_same_as_previous_returns_reused(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5, is_password_change_required=True)
    repository.find_password_history_hashes.return_value = [
        _hash("Another4$x"),
        _hash(_NEW_PASSWORD),
    ]

    check = await service.check_password_change(5, PASSWORD, _NEW_PASSWORD, history_count=3)

    assert check == PasswordChangeCheck(
        outcome=PasswordChangeOutcome.CREDENTIAL_REUSED, was_change_required=True
    )


async def test_check_password_change_unknown_account_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.check_password_change(5, PASSWORD, _NEW_PASSWORD, history_count=3)


async def test_change_password_valid_saves_history_and_new_hash(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)
    expires_at = datetime(2026, 12, 14, 3, 0, tzinfo=UTC)

    await service.change_password(
        5,
        _NEW_PASSWORD,
        history_count=3,
        refresh_token_hash="b" * 64,
        refresh_token_expires_at=expires_at,
    )

    # 바뀌기 전 비밀번호를 이력에 넣고, 현재를 뺀 2개만 남긴다.
    old_hash = build_account().password_hash
    repository.create_password_history.assert_awaited_once_with(5, old_hash)
    repository.delete_old_password_histories.assert_awaited_once_with(5, keep_count=2)
    account_id, data = repository.update_password.await_args.args
    assert account_id == 5
    assert isinstance(data, PasswordUpdateData)
    assert (data.refresh_token_hash, data.refresh_token_expires_at) == ("b" * 64, expires_at)
    assert verify_password(_NEW_PASSWORD, data.password_hash)


async def test_change_password_history_count_one_keeps_no_history(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)

    await service.change_password(
        5,
        _NEW_PASSWORD,
        history_count=1,
        refresh_token_hash="b" * 64,
        refresh_token_expires_at=datetime(2026, 12, 14, 3, 0, tzinfo=UTC),
    )

    repository.create_password_history.assert_not_awaited()
    repository.delete_old_password_histories.assert_awaited_once_with(5, keep_count=0)


async def test_change_password_unknown_account_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.change_password(
            5,
            _NEW_PASSWORD,
            history_count=3,
            refresh_token_hash="b" * 64,
            refresh_token_expires_at=datetime(2026, 12, 14, 3, 0, tzinfo=UTC),
        )

    repository.update_password.assert_not_awaited()


async def test_verify_login_change_required_account_returns_change_required(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(
        id=5, is_password_change_required=True
    )

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=_INACTIVE_DAYS)

    assert check.account is not None
    assert check.account.is_password_change_required is True


# 미사용 차단 계산은 지금 시각을 고정해 경계를 본다.
_NOW = datetime(2026, 12, 14, 3, 0, tzinfo=UTC)
_DAY = timedelta(days=1)


@pytest.fixture
def _fixed_now(mocker: MockerFixture) -> None:
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(_NOW.timestamp(), UTC)

    mocker.patch("app.accounts.service.datetime", _FixedDatetime)


def _account_with_moments(
    *,
    last_visit_at: datetime | None,
    created_at: datetime,
    inactivity_released_at: datetime | None = None,
    is_active: bool = True,
) -> Account:
    account = build_account(id=5, is_active=is_active)
    account.last_visit_at = last_visit_at
    account.created_at = created_at
    account.inactivity_released_at = inactivity_released_at
    return account


@pytest.mark.usefixtures("_fixed_now")
@pytest.mark.parametrize(
    ("last_visit_at", "created_at", "released_at", "outcome"),
    [
        # 정확히 90일 지난 시각까지는 통과한다.
        (_NOW - 90 * _DAY, _NOW - 400 * _DAY, None, LoginCheckOutcome.PASSED),
        (
            _NOW - 90 * _DAY - timedelta(seconds=1),
            _NOW - 400 * _DAY,
            None,
            LoginCheckOutcome.INACTIVE,
        ),
        # 한 번도 접속하지 않았으면 만든 시각부터 센다.
        (None, _NOW - 91 * _DAY, None, LoginCheckOutcome.INACTIVE),
        (None, _NOW - 10 * _DAY, None, LoginCheckOutcome.PASSED),
        # 셋 가운데 가장 늦은 시각부터 센다.
        (_NOW - 200 * _DAY, _NOW - 10 * _DAY, None, LoginCheckOutcome.PASSED),
        (_NOW - 200 * _DAY, _NOW - 300 * _DAY, _NOW - 1 * _DAY, LoginCheckOutcome.PASSED),
        (_NOW - 100 * _DAY, _NOW - 300 * _DAY, _NOW - 91 * _DAY, LoginCheckOutcome.INACTIVE),
    ],
)
async def test_verify_login_inactivity_counts_from_latest_moment(
    service: AccountService,
    repository: AsyncMock,
    last_visit_at: datetime | None,
    created_at: datetime,
    released_at: datetime | None,
    outcome: LoginCheckOutcome,
) -> None:
    repository.get_account_by_email.return_value = _account_with_moments(
        last_visit_at=last_visit_at, created_at=created_at, inactivity_released_at=released_at
    )

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=90)

    assert (check.outcome, check.account_id) == (outcome, 5)
    assert (check.account is None) is (outcome is LoginCheckOutcome.INACTIVE)


@pytest.mark.usefixtures("_fixed_now")
async def test_verify_login_inactivity_uses_given_days(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = _account_with_moments(
        last_visit_at=_NOW - 31 * _DAY, created_at=_NOW - 400 * _DAY
    )

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=30)

    assert check.outcome is LoginCheckOutcome.INACTIVE


@pytest.mark.usefixtures("_fixed_now")
async def test_verify_login_inactive_with_wrong_password_returns_wrong_credential(
    service: AccountService, repository: AsyncMock
) -> None:
    # 틀린 비밀번호로는 계정 상태를 알 수 없다.
    repository.get_account_by_email.return_value = _account_with_moments(
        last_visit_at=None, created_at=_NOW - 400 * _DAY
    )

    check = await service.verify_login("kim@kindoc.care", "Wrong1234!", inactive_days=90)

    assert check.outcome is LoginCheckOutcome.WRONG_CREDENTIAL


@pytest.mark.usefixtures("_fixed_now")
async def test_verify_login_stopped_and_inactive_returns_stopped(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = _account_with_moments(
        last_visit_at=None, created_at=_NOW - 400 * _DAY, is_active=False
    )

    check = await service.verify_login("kim@kindoc.care", PASSWORD, inactive_days=90)

    assert check.outcome is LoginCheckOutcome.STOPPED


@pytest.mark.usefixtures("_fixed_now")
@pytest.mark.parametrize(
    ("last_visit_at", "is_inactive"),
    [(_NOW - 90 * _DAY, False), (_NOW - 91 * _DAY, True)],
)
async def test_get_session_account_returns_inactivity(
    service: AccountService,
    repository: AsyncMock,
    last_visit_at: datetime,
    is_inactive: bool,
) -> None:
    repository.get_account_by_user_key.return_value = _account_with_moments(
        last_visit_at=last_visit_at, created_at=_NOW - 400 * _DAY
    )

    account = await service.get_session_account("0b8f5c1e", inactive_days=90)

    assert account is not None
    assert account.is_inactive is is_inactive


_MANAGER = CurrentAccount(
    id=1,
    user_key="manager-key",
    name="홍관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=True,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)
_CLIENT = ClientInfo(ip_address="198.51.100.9", user_agent="Chrome/1")


async def test_create_managed_account_valid_request_requires_password_change(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_managed_account(_create_request(), _MANAGER, _CLIENT)

    data: AccountCreateData = repository.create_account.await_args.args[0]
    assert data.is_password_change_required is True


async def test_create_managed_account_valid_request_records_manager_and_client(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_managed_account(_create_request(), _MANAGER, _CLIENT)

    entry: AuditEntry = audit_service.record.await_args.args[0]
    assert entry.actor == account_actor(_MANAGER)
    assert (entry.ip_address, entry.user_agent) == ("198.51.100.9", "Chrome/1")
    assert entry.reason is None


async def test_create_account_with_center_checks_center_operating(
    service: AccountService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(_create_request(), SYSTEM_ACTOR, is_password_change_required=False)

    center_service.get_center_id_by_code.assert_awaited_once_with("H7")
    center_service.ensure_center_operating.assert_awaited_once_with(7)


async def test_create_account_without_center_skips_center_check(
    service: AccountService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)
    request = AccountCreateRequest.model_validate(
        {
            "email": "admin@kindoc.care",
            "password": PASSWORD,
            "name": "홍관리",
            "account_role": AccountRole.ADMIN,
        },
        by_name=True,
    )

    await service.create_account(request, SYSTEM_ACTOR, is_password_change_required=False)

    center_service.get_center_id_by_code.assert_not_awaited()
    center_service.ensure_center_operating.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "error"),
    [
        ("get_center_id_by_code", CenterCodeNotFoundError()),
        ("ensure_center_operating", CenterNotOperatingError()),
    ],
)
async def test_create_account_center_check_fails_saves_nothing(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    center_service: AsyncMock,
    method: str,
    error: Exception,
) -> None:
    getattr(center_service, method).side_effect = error

    with pytest.raises(type(error)):
        await service.create_account(
            _create_request(), SYSTEM_ACTOR, is_password_change_required=False
        )

    repository.create_account.assert_not_awaited()
    audit_service.record.assert_not_awaited()


def _update_request(**fields: object) -> AccountUpdateRequest:
    return AccountUpdateRequest.model_validate(
        {
            "name": "김담당",
            "phone_number": "",
            "account_role": AccountRole.USER,
            "center_code": "H7",
            "is_account_manager": False,
            "is_active": True,
            **fields,
        },
        by_name=True,
    )


def _target(
    *,
    account_role: AccountRole = AccountRole.USER,
    center_id: int | None = 7,
    is_account_manager: bool = False,
    is_active: bool = True,
) -> Account:
    """고칠 계정 (번호 5, 이름 김담당). 소속 센터를 함께 조회한 상태다."""
    return build_account(
        id=5,
        name="김담당",
        account_role=account_role,
        center=build_checkup_center(id=center_id) if center_id is not None else None,
        is_account_manager=is_account_manager,
        is_active=is_active,
    )


async def test_update_account_changed_fields_saves_and_records_only_those(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    target = _target()
    repository.get_account.return_value = target

    await service.update_account(
        5, _update_request(name="김새이름", phone_number="010-1"), _MANAGER, _CLIENT
    )

    repository.update_account.assert_awaited_once_with(
        target, {"name": "김새이름", "phone_number": "010-1"}
    )
    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.ACCOUNT_UPDATED,
            actor=account_actor(_MANAGER),
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            before_value={"name": "김담당", "phone_number": ""},
            after_value={"name": "김새이름", "phone_number": "010-1"},
            ip_address="198.51.100.9",
            user_agent="Chrome/1",
        )
    )
    repository.clear_refresh_token.assert_not_awaited()


async def test_update_account_nothing_changed_saves_and_records_nothing(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_account.return_value = _target()

    response = await service.update_account(5, _update_request(), _MANAGER, _CLIENT)

    assert response.id == 5
    repository.update_account.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_update_account_unknown_id_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.update_account(5, _update_request(), _MANAGER, _CLIENT)


async def test_update_account_turn_off_active_clears_refresh_token(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = _target()

    await service.update_account(5, _update_request(is_active=False), _MANAGER, _CLIENT)

    repository.clear_refresh_token.assert_awaited_once_with(5)


async def test_update_account_turn_on_active_keeps_refresh_token(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = _target(is_active=False)

    await service.update_account(5, _update_request(is_active=True), _MANAGER, _CLIENT)

    repository.clear_refresh_token.assert_not_awaited()


async def test_update_account_new_center_checks_center_operating(
    service: AccountService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    repository.get_account.return_value = _target()

    await service.update_account(5, _update_request(center_code="H8"), _MANAGER, _CLIENT)

    center_service.ensure_center_operating.assert_awaited_once_with(8)


async def test_update_account_same_center_skips_center_check(
    service: AccountService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    repository.get_account.return_value = _target()

    await service.update_account(5, _update_request(name="김새이름"), _MANAGER, _CLIENT)

    center_service.ensure_center_operating.assert_not_awaited()


async def test_update_account_to_admin_skips_center_check(
    service: AccountService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    target = _target()
    repository.get_account.return_value = target

    await service.update_account(
        5, _update_request(account_role=AccountRole.ADMIN, center_code=None), _MANAGER, _CLIENT
    )

    center_service.ensure_center_operating.assert_not_awaited()
    repository.update_account.assert_awaited_once_with(
        target, {"account_role": AccountRole.ADMIN, "center_id": None}
    )


async def test_update_account_new_center_fails_saves_nothing(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    center_service: AsyncMock,
) -> None:
    repository.get_account.return_value = _target()
    center_service.ensure_center_operating.side_effect = CenterNotOperatingError()

    with pytest.raises(CenterNotOperatingError):
        await service.update_account(5, _update_request(center_code="H8"), _MANAGER, _CLIENT)

    repository.update_account.assert_not_awaited()
    audit_service.record.assert_not_awaited()


_SELF = CurrentAccount(
    id=5,
    user_key="self-key",
    name="홍관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=True,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)


@pytest.mark.parametrize(
    "fields",
    [
        {"account_role": AccountRole.USER, "center_code": "H7", "is_account_manager": False},
        {"is_account_manager": False},
        {"is_active": False},
    ],
)
async def test_update_account_own_locked_field_raises_not_allowed(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    fields: dict[str, object],
) -> None:
    repository.get_account.return_value = _target(
        account_role=AccountRole.ADMIN, center_id=None, is_account_manager=True
    )
    request = _update_request(
        **(
            {"account_role": AccountRole.ADMIN, "center_code": None, "is_account_manager": True}
            | fields
        )
    )

    with pytest.raises(OwnAccountChangeNotAllowedError):
        await service.update_account(5, request, _SELF, _CLIENT)

    repository.update_account.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_update_account_own_name_saves(
    service: AccountService, repository: AsyncMock
) -> None:
    target = _target(account_role=AccountRole.ADMIN, center_id=None, is_account_manager=True)
    repository.get_account.return_value = target
    request = _update_request(
        name="김새이름", account_role=AccountRole.ADMIN, center_code=None, is_account_manager=True
    )

    await service.update_account(5, request, _SELF, _CLIENT)

    repository.update_account.assert_awaited_once_with(target, {"name": "김새이름"})


async def test_update_account_status_saves_only_active(
    service: AccountService, repository: AsyncMock
) -> None:
    target = _target()
    repository.get_account.return_value = target

    await service.update_account_status(
        5,
        AccountStatusUpdateRequest.model_validate({"is_active": False}, by_name=True),
        _MANAGER,
        _CLIENT,
    )

    repository.update_account.assert_awaited_once_with(target, {"is_active": False})
    repository.clear_refresh_token.assert_awaited_once_with(5)


async def test_update_account_status_own_account_raises_not_allowed(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = _target(account_role=AccountRole.ADMIN, center_id=None)

    with pytest.raises(OwnAccountChangeNotAllowedError):
        await service.update_account_status(
            5,
            AccountStatusUpdateRequest.model_validate({"is_active": False}, by_name=True),
            _SELF,
            _CLIENT,
        )


async def test_update_account_own_role_only_raises_not_allowed(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = _target(account_role=AccountRole.ADMIN, center_id=None)

    with pytest.raises(OwnAccountChangeNotAllowedError):
        await service.update_account(5, _update_request(), _SELF, _CLIENT)

    repository.update_account.assert_not_awaited()


async def test_update_account_status_turn_on_saves_active(
    service: AccountService, repository: AsyncMock
) -> None:
    target = _target(is_active=False)
    repository.get_account.return_value = target

    await service.update_account_status(
        5,
        AccountStatusUpdateRequest.model_validate({"is_active": True}, by_name=True),
        _MANAGER,
        _CLIENT,
    )

    repository.update_account.assert_awaited_once_with(target, {"is_active": True})


_RESET_PASSWORD = "Reset1!pass"  # pragma: allowlist secret (테스트 전용 값)


def _reset_request() -> AccountPasswordResetRequest:
    return AccountPasswordResetRequest.model_validate({"password": _RESET_PASSWORD}, by_name=True)


async def test_reset_password_keeps_previous_and_saves_new_hash(
    service: AccountService, repository: AsyncMock
) -> None:
    target = build_account(id=5)
    repository.get_account.return_value = target

    await service.reset_password(5, _reset_request(), _MANAGER, _CLIENT, history_count=3)

    repository.create_password_history.assert_awaited_once_with(5, target.password_hash)
    repository.delete_old_password_histories.assert_awaited_once_with(5, keep_count=2)
    account_id, password_hash = repository.reset_password.await_args.args
    assert account_id == 5
    assert verify_password(_RESET_PASSWORD, password_hash)
    assert repository.reset_password.await_args.kwargs == {"is_password_change_required": True}


async def test_reset_password_history_count_one_keeps_no_history(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)

    await service.reset_password(5, _reset_request(), _MANAGER, _CLIENT, history_count=1)

    repository.create_password_history.assert_not_awaited()
    repository.delete_old_password_histories.assert_awaited_once_with(5, keep_count=0)


async def test_reset_password_records_credential_reset_without_values(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)

    await service.reset_password(5, _reset_request(), _MANAGER, _CLIENT, history_count=3)

    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.CREDENTIAL_RESET,
            actor=account_actor(_MANAGER),
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            ip_address="198.51.100.9",
            user_agent="Chrome/1",
        )
    )


async def test_reset_password_unknown_id_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.reset_password(5, _reset_request(), _MANAGER, _CLIENT, history_count=3)


async def test_reset_password_own_account_raises_not_allowed(
    service: AccountService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)

    with pytest.raises(OwnAccountChangeNotAllowedError):
        await service.reset_password(5, _reset_request(), _SELF, _CLIENT, history_count=3)

    repository.reset_password.assert_not_awaited()
    repository.create_password_history.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_list_accounts_locked_and_long_unvisited_marks_flags(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    locked = build_account(id=5, email="Kim@kindoc.care")
    old = build_account(id=6, email="lee@kindoc.care")
    old.created_at = datetime.now(UTC) - timedelta(days=_INACTIVE_DAYS + 1)
    old.last_visit_at = None
    repository.find_accounts_paged.return_value = Page[Account](
        items=[locked, old], page=1, pages=1, size=50, total=2
    )
    login_lock_service.find_locked_emails.return_value = {"kim@kindoc.care"}

    result = await service.list_accounts(AccountListQuery.model_validate({}))

    login_lock_service.find_locked_emails.assert_awaited_once_with(
        ["Kim@kindoc.care", "lee@kindoc.care"]
    )
    assert [(item.is_locked, item.is_inactive) for item in result.items] == [
        (True, False),
        (False, True),
    ]


async def test_get_account_detail_locked_and_long_unvisited_marks_flags(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    account = build_account(id=5, email="Kim@kindoc.care")
    account.created_at = datetime.now(UTC) - timedelta(days=_INACTIVE_DAYS + 1)
    repository.get_account.return_value = account
    login_lock_service.find_locked_emails.return_value = {"kim@kindoc.care"}

    response = await service.get_account_detail(5)

    login_lock_service.find_locked_emails.assert_awaited_once_with(["Kim@kindoc.care"])
    assert (response.is_locked, response.is_inactive) == (True, True)


async def test_unlock_account_releases_lock_and_inactivity_and_records_before(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
) -> None:
    account = build_account(id=5, email="Kim@kindoc.care")
    account.created_at = datetime.now(UTC) - timedelta(days=_INACTIVE_DAYS + 1)
    repository.get_account.return_value = account
    login_lock_service.find_locked_emails.return_value = {"kim@kindoc.care"}
    before = datetime.now(UTC)

    await service.unlock_account(5, _MANAGER, _CLIENT)

    login_lock_service.release.assert_awaited_once_with("Kim@kindoc.care")
    account_id, released_at = repository.update_inactivity_released_at.await_args.args
    assert account_id == 5
    assert released_at >= before
    audit_service.record.assert_awaited_once_with(
        AuditEntry(
            action=AuditAction.LOGIN_UNLOCKED,
            actor=account_actor(_MANAGER),
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            before_value={"is_locked": True, "is_inactive": True},
            ip_address="198.51.100.9",
            user_agent="Chrome/1",
        )
    )


async def test_unlock_account_not_locked_still_releases_and_records(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
) -> None:
    repository.get_account.return_value = build_account(id=5)

    await service.unlock_account(5, _MANAGER, _CLIENT)

    login_lock_service.release.assert_awaited_once()
    entry: AuditEntry = audit_service.record.await_args.args[0]
    assert entry.before_value == {"is_locked": False, "is_inactive": False}


async def test_unlock_account_unknown_id_raises_not_found(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.unlock_account(5, _MANAGER, _CLIENT)

    login_lock_service.release.assert_not_awaited()


_NEW_PASSWORD = "Restore1!pass"  # pragma: allowlist secret (테스트 전용 값)


def _manager_account() -> Account:
    return build_account(id=5, email="Admin@kindoc.care", is_account_manager=True)


async def test_restore_account_manager_saves_password_and_unlocks_as_system(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    login_lock_service: AsyncMock,
) -> None:
    target = _manager_account()
    repository.get_account_by_email.return_value = target
    repository.find_password_history_hashes.return_value = []
    login_lock_service.find_locked_emails.return_value = {"admin@kindoc.care"}

    result = await service.restore_account_manager(
        "admin@kindoc.care", _NEW_PASSWORD, history_count=3
    )

    assert result is target
    repository.find_password_history_hashes.assert_awaited_once_with(5, limit=2)
    repository.create_password_history.assert_awaited_once_with(5, target.password_hash)
    account_id, password_hash = repository.reset_password.await_args.args
    assert account_id == 5
    assert verify_password(_NEW_PASSWORD, password_hash)
    assert repository.reset_password.await_args.kwargs == {"is_password_change_required": False}
    login_lock_service.release.assert_awaited_once_with("Admin@kindoc.care")
    repository.update_inactivity_released_at.assert_awaited_once()
    assert [call.args[0] for call in audit_service.record.await_args_list] == [
        AuditEntry(
            action=AuditAction.CREDENTIAL_RESET,
            actor=SYSTEM_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            reason=AuditReason.SERVER_COMMAND,
        ),
        AuditEntry(
            action=AuditAction.LOGIN_UNLOCKED,
            actor=SYSTEM_ACTOR,
            target_type=AuditTargetType.ACCOUNT,
            target_id="5",
            reason=AuditReason.SERVER_COMMAND,
            before_value={"is_locked": True, "is_inactive": False},
        ),
    ]


async def test_restore_account_manager_unknown_email_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.restore_account_manager("x@kindoc.care", _NEW_PASSWORD, history_count=3)


async def test_restore_account_manager_not_manager_raises_not_manager(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(id=5, is_account_manager=False)

    with pytest.raises(AccountNotManagerError):
        await service.restore_account_manager("kim@kindoc.care", _NEW_PASSWORD, history_count=3)

    repository.reset_password.assert_not_awaited()
    login_lock_service.release.assert_not_awaited()


async def test_restore_account_manager_current_password_raises_reused(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = _manager_account()
    repository.find_password_history_hashes.return_value = []

    with pytest.raises(AccountPasswordReusedError):
        await service.restore_account_manager("admin@kindoc.care", PASSWORD, history_count=3)

    repository.reset_password.assert_not_awaited()
    login_lock_service.release.assert_not_awaited()


async def test_restore_account_manager_recent_password_raises_reused(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = _manager_account()
    repository.find_password_history_hashes.return_value = [
        bcrypt.hashpw(_NEW_PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()
    ]

    with pytest.raises(AccountPasswordReusedError):
        await service.restore_account_manager("admin@kindoc.care", _NEW_PASSWORD, history_count=3)

    repository.reset_password.assert_not_awaited()


async def test_list_accounts_login_blocked_query_passes_locked_emails_and_cutoff(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    repository.find_accounts_paged.return_value = Page[Account](
        items=[], page=1, pages=0, size=50, total=0
    )
    login_lock_service.find_all_locked_emails.return_value = ["kim@kindoc.care"]
    query = AccountListQuery.model_validate(
        {"is_login_blocked": False, "is_account_manager": True}, by_name=True
    )
    before = datetime.now(UTC)

    await service.list_accounts(query)

    kwargs = repository.find_accounts_paged.await_args.kwargs
    assert kwargs["is_account_manager"] is True
    login_block: AccountLoginBlockFilter = kwargs["login_block"]
    assert (login_block.is_blocked, login_block.locked_emails) == (False, ["kim@kindoc.care"])
    expected_cutoff = before - timedelta(days=_INACTIVE_DAYS)
    assert (
        expected_cutoff
        <= login_block.inactive_before
        <= datetime.now(UTC) - timedelta(days=_INACTIVE_DAYS)
    )


async def test_list_accounts_no_login_blocked_query_skips_lock_lookup(
    service: AccountService, repository: AsyncMock, login_lock_service: AsyncMock
) -> None:
    repository.find_accounts_paged.return_value = Page[Account](
        items=[], page=1, pages=0, size=50, total=0
    )

    await service.list_accounts(AccountListQuery.model_validate({}))

    login_lock_service.find_all_locked_emails.assert_not_awaited()


async def test_update_account_unknown_center_code_raises_not_found_and_saves_nothing(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    center_service: AsyncMock,
) -> None:
    repository.get_account.return_value = _target()
    center_service.get_center_id_by_code.side_effect = CenterCodeNotFoundError()

    with pytest.raises(CenterCodeNotFoundError):
        await service.update_account(5, _update_request(center_code="H99"), _MANAGER, _CLIENT)

    center_service.get_center_id_by_code.assert_awaited_once_with("H99")
    repository.update_account.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_get_totp_credential_unregistered_returns_none(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = build_account(id=5)

    assert await service.get_totp_credential(5) is None


async def test_get_totp_credential_registered_returns_encrypted_secret_and_step(
    service: AccountService, repository: AsyncMock
) -> None:
    account = build_account(id=5)
    account.totp_secret_encrypted = "encrypted"  # pragma: allowlist secret (테스트 전용 값)
    account.totp_last_used_step = 100
    repository.get_account.return_value = account

    credential = await service.get_totp_credential(5)

    assert credential == TotpCredential(totp_secret_encrypted="encrypted", last_used_step=100)
