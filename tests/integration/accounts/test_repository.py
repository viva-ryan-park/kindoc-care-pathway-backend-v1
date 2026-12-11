"""AccountRepository 통합 테스트 — 실제 MySQL 에서 저장과 고유 제약을 본다."""

import pytest
from fastapi import FastAPI
from tortoise.exceptions import IntegrityError

from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateData
from app.db.models import Account
from app.enums.accounts import AccountType
from tests.factories.accounts import PASSWORD_HASH, create_account


@pytest.fixture
def repository(app: FastAPI) -> AccountRepository:
    # app fixture 가 DB 연결 풀을 열어 둔다.
    return AccountRepository()


def _create_data(
    email: str, user_key: str = "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f"
) -> AccountCreateData:
    return AccountCreateData(
        user_key=user_key,
        email=email,
        password_hash=PASSWORD_HASH,
        name="김담당",
        phone_number="010-1234-5678",
        account_type=AccountType.USER,
        center_id=7,
        is_active=True,
    )


async def test_create_account_valid_data_saves_all_fields(repository: AccountRepository) -> None:
    account = await repository.create_account(_create_data("kim@kindoc.care"))

    saved = await Account.get(id=account.id)
    assert saved.user_key == "0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f"
    assert (saved.email, saved.password_hash, saved.name) == (
        "kim@kindoc.care",
        PASSWORD_HASH,
        "김담당",
    )
    assert (saved.phone_number, saved.account_type, saved.center_id) == (
        "010-1234-5678",
        AccountType.USER,
        7,
    )
    assert saved.is_active is True
    assert saved.refresh_token_hash == ""
    assert saved.last_visit_at is None


async def test_create_account_email_differs_only_in_case_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    # DB 정렬 규칙이 대소문자를 구분하지 않아 대소문자만 다른 주소도 같은 주소로 본다.
    await create_account(email="kim@kindoc.care")

    with pytest.raises(IntegrityError):
        await repository.create_account(_create_data("Kim@kindoc.care"))


async def test_create_account_duplicated_user_key_raises_integrity_error(
    repository: AccountRepository,
) -> None:
    await repository.create_account(_create_data("kim@kindoc.care", user_key="same-key"))

    with pytest.raises(IntegrityError):
        await repository.create_account(_create_data("lee@kindoc.care", user_key="same-key"))
