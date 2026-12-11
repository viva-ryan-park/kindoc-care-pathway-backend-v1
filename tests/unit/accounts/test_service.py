"""AccountService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pytest_mock import MockerFixture
from tortoise.exceptions import IntegrityError

from app.accounts.exceptions import AccountEmailDuplicatedError
from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateData, AccountCreateRequest
from app.accounts.service import AccountService
from app.enums.accounts import AccountType
from app.lib.passwords import verify_password
from tests.factories.accounts import PASSWORD, build_account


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
