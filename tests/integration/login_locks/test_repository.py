"""LoginLockRepository 통합 테스트 — 실제 MySQL 에서 세기·잠금 찾기·정리 쿼리를 본다."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI

from app.db.models import Account, LoginFailure, LoginLock
from app.enums.login_locks import LoginLockScope
from app.login_locks.repository import LoginLockRepository
from app.login_locks.schemas import LoginFailureCreateData
from tests.factories.accounts import create_account
from tests.factories.login_locks import EMAIL, IP, create_login_failures, create_login_lock


@pytest.fixture
def repository(app: FastAPI) -> LoginLockRepository:
    # app fixture 가 DB 연결 풀을 열어 둔다.
    return LoginLockRepository()


async def test_create_failure_saves_all_fields(repository: LoginLockRepository) -> None:
    account = await create_account(email=EMAIL)
    failed_at = datetime.now(UTC).replace(microsecond=0)

    await repository.create_failure(
        LoginFailureCreateData(
            email=EMAIL, account_id=account.id, ip_address=IP, failed_at=failed_at
        )
    )

    saved = await LoginFailure.get()
    assert (saved.email, saved.account_id, saved.ip_address, saved.failed_at) == (
        EMAIL,
        account.id,
        IP,
        failed_at,
    )


async def test_create_failure_account_deleted_keeps_failure(
    repository: LoginLockRepository,
) -> None:
    # 계정이 지워져도 실패 수는 남아야 같은 이메일을 계속 막는다.
    account = await create_account(email=EMAIL)
    await repository.create_failure(
        LoginFailureCreateData(
            email=EMAIL, account_id=account.id, ip_address=IP, failed_at=datetime.now(UTC)
        )
    )

    await Account.filter(id=account.id).delete()

    assert await repository.count_failures(EMAIL) == 1


async def test_count_failures_filters_by_email_time_and_ip(repository: LoginLockRepository) -> None:
    await create_login_failures(2, ago=timedelta(minutes=5))
    await create_login_failures(1, ago=timedelta(minutes=5), ip_address="198.51.100.9")
    await create_login_failures(3, ago=timedelta(minutes=20))
    await create_login_failures(4, ago=timedelta(minutes=5), email="lee@kindoc.care")
    now = datetime.now(UTC)

    total = await repository.count_failures(EMAIL)
    recent = await repository.count_failures(EMAIL, since=now - timedelta(minutes=10))
    recent_ip = await repository.count_failures(
        EMAIL, since=now - timedelta(minutes=10), ip_address=IP
    )

    assert (total, recent, recent_ip) == (6, 3, 2)


async def test_delete_failures_deletes_only_that_email(repository: LoginLockRepository) -> None:
    await create_login_failures(2)
    await create_login_failures(1, email="lee@kindoc.care")

    await repository.delete_failures(EMAIL)

    assert await LoginFailure.filter(email=EMAIL).count() == 0
    assert await LoginFailure.filter(email="lee@kindoc.care").count() == 1


async def test_get_active_locks_returns_only_locks_applying_now(
    repository: LoginLockRepository,
) -> None:
    now = datetime.now(UTC)
    email_lock = await create_login_lock(locked_until=now + timedelta(minutes=5))
    ip_lock = await create_login_lock(
        scope=LoginLockScope.EMAIL_AND_IP, ip_address=IP, locked_until=now + timedelta(minutes=5)
    )
    consecutive = await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)
    # 아래는 고르지 않는다: 다른 IP, 끝난 잠금, 다른 이메일
    await create_login_lock(
        scope=LoginLockScope.EMAIL_AND_IP,
        ip_address="198.51.100.9",
        locked_until=now + timedelta(minutes=5),
    )
    await create_login_lock(locked_until=now - timedelta(seconds=1))
    await create_login_lock(email="lee@kindoc.care", locked_until=now + timedelta(minutes=5))

    locks = await repository.get_active_locks(EMAIL, IP, now)

    assert {lock.id for lock in locks} == {email_lock.id, ip_lock.id, consecutive.id}


async def test_delete_stale_deletes_old_failures_and_ended_locks(
    repository: LoginLockRepository,
) -> None:
    now = datetime.now(UTC)
    await create_login_failures(1, ago=timedelta(days=30, seconds=1))
    await create_login_failures(1, ago=timedelta(days=29))
    await create_login_lock(locked_until=now - timedelta(seconds=1))
    running = await create_login_lock(locked_until=now + timedelta(minutes=1))
    until_unlocked = await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)

    await repository.delete_stale(failed_before=now - timedelta(days=30), now=now)

    assert await LoginFailure.all().count() == 1
    assert {lock.id for lock in await LoginLock.all()} == {running.id, until_unlocked.id}


async def test_find_locked_emails_returns_emails_with_active_lock_of_any_scope(
    repository: LoginLockRepository,
) -> None:
    now = datetime.now(UTC)
    later = now + timedelta(minutes=30)
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES, email="kim@kindoc.care")
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=later, email="lee@kindoc.care")
    await create_login_lock(
        scope=LoginLockScope.EMAIL_AND_IP,
        locked_until=later,
        email="park@kindoc.care",
        ip_address=IP,
    )
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES, email="other@kindoc.care")

    result = await repository.find_locked_emails(
        ["kim@kindoc.care", "lee@kindoc.care", "park@kindoc.care", "none@kindoc.care"], now
    )

    assert result == {"kim@kindoc.care", "lee@kindoc.care", "park@kindoc.care"}


async def test_find_locked_emails_ended_time_lock_not_locked(
    repository: LoginLockRepository,
) -> None:
    now = datetime.now(UTC)
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=now, email="lee@kindoc.care")
    await create_login_lock(
        scope=LoginLockScope.EMAIL_AND_IP,
        locked_until=now - timedelta(minutes=1),
        email="park@kindoc.care",
        ip_address=IP,
    )

    result = await repository.find_locked_emails(["lee@kindoc.care", "park@kindoc.care"], now)

    assert result == set()


async def test_delete_locks_deletes_every_scope_of_that_email_only(
    repository: LoginLockRepository,
) -> None:
    later = datetime.now(UTC) + timedelta(minutes=30)
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=later)
    await create_login_lock(scope=LoginLockScope.EMAIL_AND_IP, locked_until=later, ip_address=IP)
    other = await create_login_lock(email="lee@kindoc.care")

    await repository.delete_locks(EMAIL)

    assert [lock.id for lock in await LoginLock.all()] == [other.id]


async def test_find_all_locked_emails_returns_active_lock_emails_once(
    repository: LoginLockRepository,
) -> None:
    now = datetime.now(UTC)
    later = now + timedelta(minutes=30)
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES, email="kim@kindoc.care")
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=later, email="kim@kindoc.care")
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=later, email="lee@kindoc.care")
    await create_login_lock(
        scope=LoginLockScope.EMAIL_AND_IP,
        locked_until=later,
        email="park@kindoc.care",
        ip_address=IP,
    )
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=now, email="choi@kindoc.care")

    result = await repository.find_all_locked_emails(now)

    assert sorted(result) == ["kim@kindoc.care", "lee@kindoc.care", "park@kindoc.care"]
