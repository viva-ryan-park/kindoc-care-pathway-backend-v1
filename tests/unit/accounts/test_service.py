"""AccountService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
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
    PasswordReusedError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateRequest, TotpCredential, TotpRegistrationData
from app.accounts.service import AccountService
from app.audit_logs.service import AuditLogService
from app.core.pagination import PageParams
from app.enums.accounts import AccountStatus, AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.lib.passwords import hash_password, verify_password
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
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock, audit_service: AsyncMock) -> AccountService:
    return AccountService(repository, audit_service)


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

    response = await service.create_account(_request(), actor_account_id=None)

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
        await service.create_account(_request(password=WEAK_PASSWORD), actor_account_id=None)

    repository.create_account.assert_not_awaited()


@pytest.mark.parametrize(
    ("account_type", "center_id"),
    [(AccountType.USER, None), (AccountType.ADMIN, 3)],
)
async def test_create_account_center_mismatch_raises_center_invalid(
    service: AccountService, repository: AsyncMock, account_type: AccountType, center_id: int | None
) -> None:
    with pytest.raises(AccountCenterInvalidError):
        await service.create_account(
            _request(account_type=account_type, center_id=center_id), actor_account_id=None
        )

    repository.create_account.assert_not_awaited()


async def test_create_account_duplicated_email_raises_email_duplicated(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.create_account.side_effect = IntegrityError("Duplicate entry")

    with pytest.raises(AccountEmailDuplicatedError):
        await service.create_account(_request(), actor_account_id=None)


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


@pytest.mark.parametrize(
    ("actor_account_id", "reason"), [(None, AuditReason.SERVER_COMMAND), (3, None)]
)
async def test_create_account_records_account_created(
    service: AccountService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    actor_account_id: int | None,
    reason: AuditReason | None,
) -> None:
    repository.create_account.return_value = build_account(id=7)

    await service.create_account(_request(), actor_account_id=actor_account_id)

    entry = audit_service.record.await_args.args[0]
    assert (entry.event, entry.reason) == (AuditEvent.ACCOUNT_CREATED, reason)
    assert (entry.actor_account_id, entry.target_account_id) == (actor_account_id, 7)


async def test_register_totp_passes_data_and_returns_result(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.update_totp_registration.return_value = True
    data = TotpRegistrationData(
        account_id=7,
        totp_secret_encrypted="encrypted",  # pragma: allowlist secret (테스트 전용 값)
        registered_at=datetime.now(UTC),
        used_step=1,
    )

    is_registered = await service.register_totp(data)

    assert is_registered is True
    repository.update_totp_registration.assert_awaited_once_with(data)


async def test_get_totp_credential_registered_returns_credential(
    service: AccountService, repository: AsyncMock
) -> None:
    account = build_account(id=7)
    account.totp_secret_encrypted = "encrypted"  # pragma: allowlist secret (테스트 전용 값)
    account.totp_last_used_step = 100
    repository.get_account.return_value = account

    credential = await service.get_totp_credential(7)

    assert credential == TotpCredential(totp_secret_encrypted="encrypted", last_used_step=100)


@pytest.mark.parametrize("case", ["missing", "not_registered"])
async def test_get_totp_credential_missing_or_not_registered_returns_none(
    service: AccountService, repository: AsyncMock, case: str
) -> None:
    repository.get_account.return_value = None if case == "missing" else build_account(id=7)

    assert await service.get_totp_credential(7) is None


async def test_record_totp_use_passes_step_and_returns_result(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.update_totp_last_used_step.return_value = False

    is_recorded = await service.record_totp_use(7, 100)

    assert is_recorded is False
    repository.update_totp_last_used_step.assert_awaited_once_with(7, 100)


_NEW_PASSWORD = "NewPassword2@"  # pragma: allowlist secret (테스트 전용 값)


async def test_change_password_valid_saves_hash_history_and_clears_required(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.find_recent_password_hashes.return_value = [hash_password(PASSWORD)]
    repository.get_account.return_value = build_account(id=7)
    changed_at = datetime.now(UTC)

    await service.change_password(7, _NEW_PASSWORD, history_count=3, changed_at=changed_at)

    repository.find_recent_password_hashes.assert_awaited_once_with(7, 3)
    data = repository.update_password.await_args.args[0]
    assert (data.account_id, data.changed_at) == (7, changed_at)
    assert verify_password(_NEW_PASSWORD, data.password_hash)
    assert repository.create_password_history.await_args.args[1] == data.password_hash


async def test_change_password_weak_raises_policy_violation(
    service: AccountService, repository: AsyncMock
) -> None:
    with pytest.raises(PasswordPolicyViolationError):
        await service.change_password(
            7, WEAK_PASSWORD, history_count=3, changed_at=datetime.now(UTC)
        )

    repository.update_password.assert_not_awaited()


async def test_change_password_recent_password_raises_reused(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.find_recent_password_hashes.return_value = [
        hash_password(PASSWORD),
        hash_password(_NEW_PASSWORD),
    ]

    with pytest.raises(PasswordReusedError):
        await service.change_password(
            7, _NEW_PASSWORD, history_count=3, changed_at=datetime.now(UTC)
        )

    repository.update_password.assert_not_awaited()
    repository.create_password_history.assert_not_awaited()


async def test_find_accounts_paged_passes_filters_and_converts(
    service: AccountService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    account = build_account(id=4)
    account.last_login_at = datetime.now(UTC)
    page = mocker.MagicMock(items=[account], page=1, pages=1, size=20, total=1)
    repository.find_accounts_paged.return_value = page
    params = PageParams()

    result = await service.find_accounts_paged(
        params, keyword="홍길", center_id=2, status=AccountStatus.ACTIVE
    )

    repository.find_accounts_paged.assert_awaited_once_with(
        params, keyword="홍길", center_id=2, status=AccountStatus.ACTIVE
    )
    assert [item.id for item in result.items] == [4]
    assert result.items[0].last_login_at is not None


async def test_get_account_detail_missing_raises_not_found(
    service: AccountService, repository: AsyncMock
) -> None:
    repository.get_account.return_value = None

    with pytest.raises(AccountNotFoundError):
        await service.get_account_detail(9)
