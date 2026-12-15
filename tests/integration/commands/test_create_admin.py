"""첫 관리자 만들기 명령 — 실제 DB 에 관리자 계정이 남는지 본다."""

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from pytest_mock import MockerFixture

from app.audit_logs.repository import AuditLogRepository
from app.commands.create_admin import create_admin
from app.db.models import Account, AuditLog
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType
from app.lib.passwords import RULE_DESCRIPTION, verify_password
from tests.factories.accounts import PASSWORD


def _answers(*values: str) -> Callable[[str], str]:
    remaining: Iterator[str] = iter(values)
    return lambda _prompt: next(remaining)


async def test_create_admin_valid_input_saves_active_admin_account(app: FastAPI) -> None:
    exit_code = await create_admin("admin@kindoc.care", "홍길동", _answers(PASSWORD, PASSWORD))

    assert exit_code == 0
    account = await Account.get(email="admin@kindoc.care")
    assert (account.name, account.account_role) == ("홍길동", AccountRole.ADMIN)
    assert account.center_id is None
    assert account.is_active is True
    assert account.is_account_manager is True
    assert account.is_password_change_required is False
    assert verify_password(PASSWORD, account.password_hash)


@pytest.mark.parametrize(
    ("email", "name", "passwords"),
    [
        ("admin@kindoc.care", "홍길동", (PASSWORD, PASSWORD + "x")),
        ("not-an-email", "홍길동", (PASSWORD, PASSWORD)),
        ("admin@kindoc.care", "가" * 31, (PASSWORD, PASSWORD)),
        ("admin@kindoc.care", "홍길동", ("short1!", "short1!")),
    ],
)
async def test_create_admin_invalid_input_returns_failure_without_saving(
    app: FastAPI, email: str, name: str, passwords: tuple[str, str]
) -> None:
    exit_code = await create_admin(email, name, _answers(*passwords))

    assert exit_code == 1
    assert await Account.all().count() == 0


async def test_create_admin_password_breaking_rule_prints_rule(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = await create_admin("admin@kindoc.care", "홍길동", _answers("abcdefgh", "abcdefgh"))

    assert exit_code == 1
    assert capsys.readouterr().err.strip() == RULE_DESCRIPTION


async def test_create_admin_existing_email_returns_failure(app: FastAPI) -> None:
    await create_admin("admin@kindoc.care", "홍길동", _answers(PASSWORD, PASSWORD))

    exit_code = await create_admin("admin@kindoc.care", "김철수", _answers(PASSWORD, PASSWORD))

    assert exit_code == 1
    assert await Account.all().count() == 1


async def test_create_admin_valid_input_saves_system_log(app: FastAPI) -> None:
    await create_admin("admin@kindoc.care", "홍길동", _answers(PASSWORD, PASSWORD))

    account = await Account.get(email="admin@kindoc.care")
    [log] = await AuditLog.all()
    assert (log.action, log.actor_type, log.actor_account_id) == (
        AuditAction.ACCOUNT_CREATED,
        AuditActorType.SYSTEM,
        None,
    )
    assert (log.target_id, log.reason) == (str(account.id), "SERVER_COMMAND")
    assert (log.ip_address, log.user_agent) == (None, None)
    assert log.after_value == {
        "email": "admin@kindoc.care",
        "name": "홍길동",
        "phone_number": "",
        "account_role": "ADMIN",
        "access_service": "PATHWAY",
        "center_id": None,
        "is_account_manager": True,
        "is_active": True,
        "is_password_change_required": False,
    }


async def test_create_admin_log_save_fails_saves_no_account(
    app: FastAPI, mocker: MockerFixture
) -> None:
    # 기록 없이 계정이 생기면 안 된다.
    mocker.patch.object(AuditLogRepository, "create_audit_log", side_effect=RuntimeError("db down"))

    with pytest.raises(RuntimeError):
        await create_admin("admin@kindoc.care", "홍길동", _answers(PASSWORD, PASSWORD))

    assert await Account.filter(email="admin@kindoc.care").count() == 0
