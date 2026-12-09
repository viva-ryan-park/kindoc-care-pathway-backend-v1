"""AccountService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture
from tortoise.exceptions import IntegrityError

from app.accounts import service as service_module
from app.accounts.exceptions import (
    AccountCenterInvalidError,
    AccountEmailDuplicatedError,
    AccountNotFoundError,
    PasswordPolicyViolationError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateRequest
from app.accounts.service import AccountService
from app.enums.accounts import AccountType
from app.lib.passwords import verify_password
from tests.factories.accounts import PASSWORD, WEAK_PASSWORD, build_account


@asynccontextmanager
async def _no_transaction() -> AsyncIterator[None]:
    yield


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # 단위 테스트에는 DB 가 없으므로 트랜잭션을 아무 일도 하지 않는 것으로 바꾼다.
    mocker.patch("app.accounts.service.in_transaction", _no_transaction)
    mock: AsyncMock = mocker.create_autospec(AccountRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> AccountService:
    return AccountService(repository)


def _request(**overrides: object) -> AccountCreateRequest:
    values: dict[str, object] = {
        "email": " Admin@Example.com ",
        "name": "홍길동",
        "account_type": AccountType.ADMIN,
        "password": PASSWORD,
    }
    values.update(overrides)
    return AccountCreateRequest.model_validate(values)


async def test_create_account_valid_request_saves_hash_and_history(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.return_value = build_account(
        id=7, email="admin@example.com", account_type=AccountType.ADMIN, center_id=None
    )

    response = await service.create_account(_request())

    data = repository.create_account.await_args.args[0]
    assert data.email == "admin@example.com"
    assert data.password_hash != PASSWORD
    assert verify_password(PASSWORD, data.password_hash)
    repository.create_password_history.assert_awaited_once_with(
        repository.create_account.return_value, data.password_hash
    )
    assert response.id == 7


async def test_create_account_weak_password_raises_policy_violation(
    service: AccountService, repository: AsyncMock
) -> None:
    with pytest.raises(PasswordPolicyViolationError):
        await service.create_account(_request(password=WEAK_PASSWORD))

    repository.create_account.assert_not_awaited()


@pytest.mark.parametrize(
    ("account_type", "center_id"),
    [(AccountType.USER, None), (AccountType.ADMIN, 3)],
)
async def test_create_account_center_mismatch_raises_center_invalid(
    service: AccountService, repository: AsyncMock, account_type: AccountType, center_id: int | None
) -> None:
    with pytest.raises(AccountCenterInvalidError):
        await service.create_account(_request(account_type=account_type, center_id=center_id))

    repository.create_account.assert_not_awaited()


async def test_create_account_duplicated_email_raises_email_duplicated(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.side_effect = IntegrityError("Duplicate entry")

    with pytest.raises(AccountEmailDuplicatedError):
        await service.create_account(_request())


async def test_get_account_missing_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.get_account(1)


async def test_verify_credentials_matching_password_returns_account(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.return_value = build_account(id=7)

    account = await service.verify_credentials(" User@Example.com ", PASSWORD)

    assert account is not None
    assert account.id == 7
    repository.get_account_by_email.assert_awaited_once_with("user@example.com")


@pytest.mark.parametrize("has_account", [True, False])
async def test_verify_credentials_wrong_password_or_missing_account_returns_none(
    service: AccountService, repository: AsyncMock, mocker: MockerFixture, has_account: bool
) -> None:
    repository.get_account_by_email.return_value = build_account() if has_account else None
    spy = mocker.spy(service_module, "verify_password")

    assert await service.verify_credentials("user@example.com", WEAK_PASSWORD) is None
    # 없는 계정에도 비밀번호 확인을 한 번 한다 — 응답 시간으로 계정이 있는지 알 수 없게
    assert spy.call_count == 1


async def test_lock_account_missing_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_for_update.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.lock_account(1)


async def test_get_account_id_by_email_normalizes_and_returns_id_or_none(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account_by_email.side_effect = [build_account(id=7), None]

    found = await service.get_account_id_by_email(" User@Example.com ")
    missing = await service.get_account_id_by_email("missing@example.com")

    assert (found, missing) == (7, None)
    assert repository.get_account_by_email.await_args_list[0].args == ("user@example.com",)
