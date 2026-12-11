"""첫 관리자 만들기 명령 — 실제 DB 에 관리자 계정이 남는지 본다."""

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI

from app.commands.create_admin import create_admin
from app.db.models import Account
from app.enums.accounts import AccountType
from app.lib.passwords import verify_password
from tests.factories.accounts import PASSWORD


def _answers(*values: str) -> Callable[[str], str]:
    remaining: Iterator[str] = iter(values)
    return lambda _prompt: next(remaining)


async def test_create_admin_valid_input_saves_active_admin_account(app: FastAPI) -> None:
    exit_code = await create_admin("admin@kindoc.care", "홍길동", _answers(PASSWORD, PASSWORD))

    assert exit_code == 0
    account = await Account.get(email="admin@kindoc.care")
    assert (account.name, account.account_type) == ("홍길동", AccountType.ADMIN)
    assert account.center_id is None
    assert account.is_active is True
    assert verify_password(PASSWORD, account.password_hash)


@pytest.mark.parametrize(
    ("email", "name", "passwords"),
    [
        ("admin@kindoc.care", "홍길동", (PASSWORD, PASSWORD + "x")),
        ("not-an-email", "홍길동", (PASSWORD, PASSWORD)),
        ("admin@kindoc.care", "가" * 31, (PASSWORD, PASSWORD)),
    ],
)
async def test_create_admin_invalid_input_returns_failure_without_saving(
    app: FastAPI, email: str, name: str, passwords: tuple[str, str]
) -> None:
    exit_code = await create_admin(email, name, _answers(*passwords))

    assert exit_code == 1
    assert await Account.all().count() == 0


async def test_create_admin_existing_email_returns_failure(app: FastAPI) -> None:
    await create_admin("admin@kindoc.care", "홍길동", _answers(PASSWORD, PASSWORD))

    exit_code = await create_admin("admin@kindoc.care", "김철수", _answers(PASSWORD, PASSWORD))

    assert exit_code == 1
    assert await Account.all().count() == 1
