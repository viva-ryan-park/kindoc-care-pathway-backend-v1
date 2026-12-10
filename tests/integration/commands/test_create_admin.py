"""첫 관리자 만들기 명령 — 실제 DB 에 관리자 계정과 비밀번호 이력이 남는지 본다."""

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI

from app.commands.create_admin import create_admin
from app.db.models import Account, AuditLog, PasswordHistory
from app.enums.accounts import AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.lib.passwords import verify_password


def _answers(*values: str) -> Callable[[str], str]:
    remaining: Iterator[str] = iter(values)
    return lambda _prompt: next(remaining)


async def test_create_admin_valid_input_saves_admin_account(app: FastAPI) -> None:
    exit_code = await create_admin(
        "Admin@Example.com", "홍길동", _answers("Password1!", "Password1!")
    )

    assert exit_code == 0
    account = await Account.get(email="admin@example.com")
    assert account.account_type == AccountType.ADMIN
    assert account.center_id is None
    assert verify_password("Password1!", account.password_hash)
    assert await PasswordHistory.filter(account_id=account.id).count() == 1
    audit_log = await AuditLog.get(target_account_id=account.id)
    assert (audit_log.event, audit_log.reason) == (
        AuditEvent.ACCOUNT_CREATED,
        AuditReason.SERVER_COMMAND,
    )
    assert audit_log.actor_account_id is None


@pytest.mark.parametrize(
    ("email", "passwords"),
    [
        ("admin@example.com", ("Password1!", "Password2!")),
        ("admin@example.com", ("password", "password")),
        ("not-an-email", ("Password1!", "Password1!")),
    ],
)
async def test_create_admin_invalid_input_returns_failure_without_saving(
    app: FastAPI, email: str, passwords: tuple[str, str]
) -> None:
    exit_code = await create_admin(email, "홍길동", _answers(*passwords))

    assert exit_code == 1
    assert await Account.all().count() == 0


async def test_create_admin_existing_email_returns_failure(app: FastAPI) -> None:
    await create_admin("admin@example.com", "홍길동", _answers("Password1!", "Password1!"))

    exit_code = await create_admin(
        "admin@example.com", "김철수", _answers("Password1!", "Password1!")
    )

    assert exit_code == 1
    assert await Account.all().count() == 1
