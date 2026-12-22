"""계정 관리자 잠금 풀기 명령 — 실제 DB 에서 잠금이 풀리고 로그인되는지 본다."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.commands.unlock_account import unlock_account
from app.db.models import Account, AuditLog, LoginFailure, LoginLock, PasswordHistory
from app.enums.audit_logs import AuditAction, AuditActorType
from app.enums.login_locks import LoginLockScope
from app.lib.passwords import RULE_DESCRIPTION, verify_password
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.login_locks import create_login_failures, create_login_lock
from tests.logins import post_login

_NEW_PASSWORD = "Restore1!pass"  # pragma: allowlist secret (테스트 전용 값)
_EMAIL = "kim@kindoc.care"


def _answers(*values: str) -> Callable[[str], str]:
    remaining: Iterator[str] = iter(values)
    return lambda _prompt: next(remaining)


async def _locked_manager() -> Account:
    account = await create_account(email=_EMAIL, is_account_manager=True)
    await Account.filter(id=account.id).update(
        created_at=datetime.now(UTC) - timedelta(days=91), last_visit_at=None
    )
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)
    await create_login_failures(3)
    return account


async def test_unlock_account_manager_unlocks_and_new_password_logs_in(
    app: FastAPI, client: AsyncClient
) -> None:
    account = await _locked_manager()

    exit_code = await unlock_account(_EMAIL, _answers(_NEW_PASSWORD, _NEW_PASSWORD))

    assert exit_code == 0
    assert not await LoginLock.exists(email=_EMAIL)
    assert not await LoginFailure.exists(email=_EMAIL)
    saved = await Account.get(id=account.id)
    assert verify_password(_NEW_PASSWORD, saved.password_hash)
    assert saved.is_password_change_required is False
    assert saved.inactivity_released_at is not None
    [history] = await PasswordHistory.filter(account_id=account.id)
    assert history.password_hash == account.password_hash
    login = await post_login(client, json={"email": _EMAIL, "password": _NEW_PASSWORD})
    assert login.status_code == 200


async def test_unlock_account_manager_saves_system_logs(app: FastAPI) -> None:
    account = await _locked_manager()

    await unlock_account(_EMAIL, _answers(_NEW_PASSWORD, _NEW_PASSWORD))

    logs = await AuditLog.all().order_by("id")
    assert [(log.action, log.actor_type, log.actor_account_id) for log in logs] == [
        (AuditAction.CREDENTIAL_RESET, AuditActorType.SYSTEM, None),
        (AuditAction.LOGIN_UNLOCKED, AuditActorType.SYSTEM, None),
    ]
    assert {(log.target_id, log.reason) for log in logs} == {(str(account.id), "SERVER_COMMAND")}
    assert logs[1].before_value == {"is_locked": True, "is_inactive": True}


async def test_unlock_account_stopped_manager_stays_stopped_and_warns(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    account = await create_account(email=_EMAIL, is_account_manager=True, is_active=False)

    exit_code = await unlock_account(_EMAIL, _answers(_NEW_PASSWORD, _NEW_PASSWORD))

    assert exit_code == 0
    assert (await Account.get(id=account.id)).is_active is False
    assert "사용 중지" in capsys.readouterr().err


@pytest.mark.parametrize(
    "passwords",
    [
        (_NEW_PASSWORD, _NEW_PASSWORD + "x"),
        ("abcdefgh", "abcdefgh"),
        (PASSWORD, PASSWORD),
    ],
)
async def test_unlock_account_bad_password_returns_failure_and_keeps_lock(
    app: FastAPI, passwords: tuple[str, str]
) -> None:
    account = await _locked_manager()

    exit_code = await unlock_account(_EMAIL, _answers(*passwords))

    assert exit_code == 1
    assert await LoginLock.exists(email=_EMAIL)
    assert (await Account.get(id=account.id)).password_hash == account.password_hash
    assert await AuditLog.all().count() == 0


async def test_unlock_account_password_breaking_rule_prints_rule(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    await _locked_manager()

    await unlock_account(_EMAIL, _answers("abcdefgh", "abcdefgh"))

    assert capsys.readouterr().err.strip() == RULE_DESCRIPTION


async def test_unlock_account_not_manager_returns_failure_and_keeps_lock(app: FastAPI) -> None:
    await create_account(email=_EMAIL, is_account_manager=False)
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)

    exit_code = await unlock_account(_EMAIL, _answers(_NEW_PASSWORD, _NEW_PASSWORD))

    assert exit_code == 1
    assert await LoginLock.exists(email=_EMAIL)


async def test_unlock_account_unknown_email_returns_failure(app: FastAPI) -> None:
    exit_code = await unlock_account("none@kindoc.care", _answers(_NEW_PASSWORD, _NEW_PASSWORD))

    assert exit_code == 1
