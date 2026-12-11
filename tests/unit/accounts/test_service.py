"""AccountService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pytest_mock import MockerFixture
from tortoise.exceptions import IntegrityError

from app.accounts.exceptions import (
    AccountEmailDuplicatedError,
    AccountNotFoundError,
    AccountStoppedError,
    LoginFailedError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import (
    AccountCreateData,
    AccountCreateRequest,
    AccountLoginRecord,
)
from app.accounts.service import AccountService
from app.enums.accounts import AccountType
from app.lib.passwords import verify_password
from tests.factories.accounts import PASSWORD, build_account, build_session_account


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(AccountRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> AccountService:
    return AccountService(repository)


def _create_request() -> AccountCreateRequest:
    return AccountCreateRequest(
        email="kim@kindoc.care",
        password=PASSWORD,
        name="김담당",
        phone_number="010-1234-5678",
        account_type=AccountType.USER,
        center_id=7,
    )


async def test_create_account_valid_request_saves_hashed_password_and_active(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(_create_request())

    data: AccountCreateData = repository.create_account.await_args.args[0]
    assert (data.email, data.name, data.phone_number) == (
        "kim@kindoc.care",
        "김담당",
        "010-1234-5678",
    )
    assert (data.account_type, data.center_id) == (AccountType.USER, 7)
    assert data.is_active is True
    assert data.password_hash != PASSWORD
    assert verify_password(PASSWORD, data.password_hash)


async def test_create_account_valid_request_returns_response_without_password(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5, email="kim@kindoc.care")

    response = await service.create_account(_create_request())

    assert (response.id, response.email) == (5, "kim@kindoc.care")
    assert "password_hash" not in response.model_dump()


async def test_create_account_duplicated_email_raises_duplicated_error(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.side_effect = IntegrityError("Duplicate entry")

    with pytest.raises(AccountEmailDuplicatedError):
        await service.create_account(_create_request())


async def test_create_account_valid_request_saves_uuid_user_key_without_prefix(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(id=5)

    await service.create_account(_create_request())
    await service.create_account(_create_request())

    first, second = (call.args[0].user_key for call in repository.create_account.await_args_list)
    # 접두어 없이 UUID 문자열 그대로다. UUID 가 아니면 UUID() 가 ValueError 를 낸다.
    assert str(UUID(first)) == first
    assert first != second


async def test_verify_login_valid_credentials_returns_login_account(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(
        id=5, name="김담당", account_type=AccountType.USER
    )

    account = await service.verify_login("kim@kindoc.care", PASSWORD)

    repository.get_account_by_email.assert_awaited_once_with("kim@kindoc.care")
    assert (account.id, account.user_key, account.name, account.account_type) == (
        5,
        "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
        "김담당",
        AccountType.USER,
    )
    assert account.has_active_session is False


async def test_verify_login_unknown_email_raises_login_failed(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = None

    with pytest.raises(LoginFailedError):
        await service.verify_login("nobody@kindoc.care", PASSWORD)


async def test_verify_login_wrong_password_raises_login_failed(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account()

    with pytest.raises(LoginFailedError):
        await service.verify_login("kim@kindoc.care", "wrong-password")


async def test_verify_login_stopped_account_with_right_password_raises_account_stopped(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(is_active=False)

    with pytest.raises(AccountStoppedError):
        await service.verify_login("kim@kindoc.care", PASSWORD)


async def test_verify_login_stopped_account_with_wrong_password_raises_login_failed(
    service: AccountService, repository: AsyncMock
) -> None:
    # 틀린 비밀번호로는 계정이 사용 중지인지 알 수 없어야 한다.
    repository.get_account_by_email.return_value = build_account(is_active=False)

    with pytest.raises(LoginFailedError):
        await service.verify_login("kim@kindoc.care", "wrong-password")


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

    account = await service.verify_login("kim@kindoc.care", PASSWORD)

    assert account.has_active_session is expected


async def test_get_session_account_known_user_key_returns_hash_and_state(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_user_key.return_value = build_account(
        id=5, refresh_token_hash="a" * 64, is_active=False
    )

    account = await service.get_session_account("0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f")

    assert account is not None
    assert (account.id, account.refresh_token_hash, account.is_active) == (5, "a" * 64, False)


async def test_get_session_account_unknown_user_key_returns_none(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_user_key.return_value = None

    assert await service.get_session_account("unknown") is None


def test_ensure_active_stopped_account_raises_account_stopped(service: AccountService) -> None:
    account = build_session_account(is_active=False)

    with pytest.raises(AccountStoppedError):
        service.ensure_active(account)


def test_ensure_active_active_account_passes(service: AccountService) -> None:
    account = build_session_account(is_active=True)

    service.ensure_active(account)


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
        id=5, name="김담당", account_type=AccountType.USER, center_id=7
    )

    account = await service.get_session_account("0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f")

    assert account is not None
    assert (account.name, account.account_type, account.center_id) == (
        "김담당",
        AccountType.USER,
        7,
    )


async def test_clear_refresh_token_passes_to_repository(
    service: AccountService, repository: AsyncMock
) -> None:
    await service.clear_refresh_token(5)

    repository.clear_refresh_token.assert_awaited_once_with(5)


async def test_get_account_known_id_returns_response(
    service: AccountService, repository: AsyncMock
) -> None:
    visited_at = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
    account = build_account(
        id=5, email="kim@kindoc.care", account_type=AccountType.USER, center_id=7
    )
    account.last_visit_at = visited_at
    repository.get_account.return_value = account

    response = await service.get_account(5)

    repository.get_account.assert_awaited_once_with(5)
    assert response.model_dump() == {
        "id": 5,
        "user_key": account.user_key,
        "email": "kim@kindoc.care",
        "name": "홍길동",
        "account_type": AccountType.USER,
        "center_id": 7,
        "is_active": True,
        "last_visit_at": visited_at,
    }


async def test_get_account_unknown_id_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.get_account(5)
