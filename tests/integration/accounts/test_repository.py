"""AccountRepository 통합 테스트 — 쿼리와 제약이 실제 MySQL 에서 기대대로 동작하는지 본다."""

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateData, PasswordUpdateData, TotpRegistrationData
from app.core.pagination import PageParams
from app.db.models import Account, PasswordHistory
from app.enums.accounts import AccountStatus, AccountType
from tests.factories.accounts import PASSWORD_HASH, create_account


@pytest.fixture
def repository(app: FastAPI) -> AccountRepository:
    # app fixture 가 DB 연결 풀을 열어 둔다.
    return AccountRepository()


def _data(email: str) -> AccountCreateData:
    return AccountCreateData(
        email=email,
        name="홍길동",
        account_type=AccountType.ADMIN,
        center_id=None,
        password_hash=PASSWORD_HASH,
        password_change_required=False,
        password_changed_at=datetime.now(UTC),
    )


async def test_create_account_new_email_saves_active_account(
    repository: AccountRepository,
) -> None:
    account = await repository.create_account(_data("admin@example.com"))

    saved = await repository.get_account(account.id)
    assert saved is not None
    assert saved.status == AccountStatus.ACTIVE
    assert saved.account_type == AccountType.ADMIN


async def test_create_account_duplicated_email_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    await create_account(email="admin@example.com")

    with pytest.raises(IntegrityError):
        await repository.create_account(_data("admin@example.com"))


async def test_get_account_by_email_missing_returns_none(repository: AccountRepository) -> None:
    assert await repository.get_account_by_email("missing@example.com") is None


async def test_create_password_history_saves_hash_for_account(
    repository: AccountRepository,
) -> None:
    account = await create_account()

    await repository.create_password_history(account, PASSWORD_HASH)

    histories = await PasswordHistory.filter(account_id=account.id)
    assert [history.password_hash for history in histories] == [PASSWORD_HASH]


async def test_get_account_for_update_in_transaction_returns_account(
    repository: AccountRepository,
) -> None:
    account = await create_account(email="user@example.com")

    async with in_transaction():
        locked = await repository.get_account_for_update(account.id)
        missing = await repository.get_account_for_update(account.id + 1000)

    assert locked is not None
    assert locked.id == account.id
    assert missing is None


async def test_update_totp_registration_only_once_per_account(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    registered_at = datetime.now(UTC)

    def _registration(encrypted: str, used_step: int) -> TotpRegistrationData:
        return TotpRegistrationData(
            account_id=account.id,
            totp_secret_encrypted=encrypted,
            registered_at=registered_at,
            used_step=used_step,
        )

    first = await repository.update_totp_registration(_registration("first", 100))
    second = await repository.update_totp_registration(_registration("second", 200))

    assert (first, second) == (True, False)
    saved = await Account.get(id=account.id)
    assert (saved.totp_secret_encrypted, saved.totp_last_used_step) == ("first", 100)
    assert saved.totp_registered_at is not None


async def test_update_totp_last_used_step_only_moves_forward(
    repository: AccountRepository,
) -> None:
    account = await create_account()

    first = await repository.update_totp_last_used_step(account.id, 100)
    same = await repository.update_totp_last_used_step(account.id, 100)
    earlier = await repository.update_totp_last_used_step(account.id, 99)
    later = await repository.update_totp_last_used_step(account.id, 101)

    assert (first, same, earlier, later) == (True, False, False, True)
    saved = await Account.get(id=account.id)
    assert saved.totp_last_used_step == 101


async def test_find_recent_password_hashes_returns_newest_first_up_to_limit(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    other = await create_account()
    for password_hash in ["first", "second", "third"]:
        await repository.create_password_history(account, password_hash)
    await repository.create_password_history(other, "other")

    hashes = await repository.find_recent_password_hashes(account.id, 2)

    assert hashes == ["third", "second"]


async def test_update_password_changes_hash_and_clears_required(
    repository: AccountRepository,
) -> None:
    account = await create_account()
    await Account.filter(id=account.id).update(password_change_required=True)
    changed_at = datetime.now(UTC).replace(microsecond=0)

    await repository.update_password(
        PasswordUpdateData(account_id=account.id, password_hash="new-hash", changed_at=changed_at)
    )

    saved = await Account.get(id=account.id)
    assert (saved.password_hash, saved.password_changed_at) == ("new-hash", changed_at)
    assert saved.password_change_required is False


async def test_find_accounts_paged_newest_first_with_filters(
    repository: AccountRepository,
) -> None:
    kim = await create_account(email="kim@example.com", center_id=1)
    await Account.filter(id=kim.id).update(name="김담당")
    lee = await create_account(email="lee@example.com", center_id=2)
    stopped = await create_account(
        email="park@example.com", center_id=1, status=AccountStatus.STOPPED
    )

    everyone = await repository.find_accounts_paged(PageParams())
    by_name = await repository.find_accounts_paged(PageParams(), keyword="김담")
    by_email = await repository.find_accounts_paged(PageParams(), keyword="LEE@")
    by_center = await repository.find_accounts_paged(PageParams(), center_id=1)
    by_status = await repository.find_accounts_paged(PageParams(), status=AccountStatus.STOPPED)
    combined = await repository.find_accounts_paged(
        PageParams(), center_id=1, status=AccountStatus.ACTIVE
    )

    assert [account.id for account in everyone.items] == [stopped.id, lee.id, kim.id]
    assert [account.id for account in by_name.items] == [kim.id]
    assert [account.id for account in by_email.items] == [lee.id]
    assert [account.id for account in by_center.items] == [stopped.id, kim.id]
    assert [account.id for account in by_status.items] == [stopped.id]
    assert [account.id for account in combined.items] == [kim.id]


async def test_find_accounts_paged_splits_pages(repository: AccountRepository) -> None:
    for _ in range(3):
        await create_account()

    page = await repository.find_accounts_paged(PageParams(page=2, size=2))

    assert (page.total, page.pages, len(page.items)) == (3, 2, 1)
