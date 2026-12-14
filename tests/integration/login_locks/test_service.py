"""LoginLockService 통합 테스트 — 실제 MySQL 에서 잠금 규칙이 시간대로 맞게 걸리고 풀리는지 본다."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI

from app.core.config import get_settings
from app.db.models import LoginLock
from app.enums.login_locks import LoginLockScope
from app.login_locks.repository import LoginLockRepository
from app.login_locks.service import LoginLockService
from tests.factories.login_locks import EMAIL, IP, create_login_failures, create_login_lock

_OTHER_IP = "198.51.100.9"


@pytest.fixture
def service(app: FastAPI) -> LoginLockService:
    # app fixture 가 테스트 설정을 넣어 둔다.
    return LoginLockService(LoginLockRepository(), get_settings())


async def test_record_failure_fifth_in_ten_minutes_locks_only_that_ip(
    service: LoginLockService,
) -> None:
    # 9분 전 실패도 최근 10분 안이다. 첫 실패부터 잰 구간이 끝나도 0이 되지 않는다.
    await create_login_failures(1, ago=timedelta(minutes=9, seconds=50))
    await create_login_failures(3, ago=timedelta(minutes=1))

    result = await service.record_failure(EMAIL, None, IP)

    assert result is not None
    assert (result.scope, result.retry_after_minutes) == (LoginLockScope.EMAIL_AND_IP, 10)
    assert await service.get_lock(EMAIL.upper(), IP) is not None
    assert await service.get_lock(EMAIL, _OTHER_IP) is None


async def test_record_failure_older_than_ten_minutes_not_counted_for_ip(
    service: LoginLockService,
) -> None:
    await create_login_failures(4, ago=timedelta(minutes=10, seconds=10))

    result = await service.record_failure(EMAIL, None, IP)

    assert result is None


async def test_record_failure_tenth_in_thirty_minutes_locks_everywhere(
    service: LoginLockService,
) -> None:
    await create_login_failures(4, ago=timedelta(minutes=25))
    await create_login_failures(4, ago=timedelta(minutes=2), ip_address=_OTHER_IP)
    await create_login_failures(1, ago=timedelta(minutes=2), ip_address="192.0.2.1")

    result = await service.record_failure(EMAIL, None, "192.0.2.1")

    assert result is not None
    assert (result.scope, result.retry_after_minutes) == (LoginLockScope.EMAIL, 30)
    assert await service.get_lock(EMAIL, "203.0.113.200") is not None


async def test_record_failure_twentieth_in_thirty_days_locks_until_unlocked(
    service: LoginLockService,
) -> None:
    await create_login_failures(10, ago=timedelta(days=29))
    await create_login_failures(9, ago=timedelta(hours=2))

    result = await service.record_failure(EMAIL, None, IP)

    assert result is not None
    assert (result.scope, result.locked_until) == (LoginLockScope.CONSECUTIVE_FAILURES, None)
    assert await service.get_lock(EMAIL, _OTHER_IP) == result


async def test_record_failure_older_than_thirty_days_deleted_and_not_counted(
    service: LoginLockService,
) -> None:
    await create_login_failures(19, ago=timedelta(days=30, minutes=1))

    result = await service.record_failure(EMAIL, None, IP)

    assert result is None
    assert await service.repository.count_failures(EMAIL) == 1


async def test_record_failure_concurrent_failures_still_lock(service: LoginLockService) -> None:
    await create_login_failures(3)

    await asyncio.gather(*(service.record_failure(EMAIL, None, IP) for _ in range(3)))

    assert await LoginLock.filter(email=EMAIL).count() >= 1
    assert await service.get_lock(EMAIL, IP) is not None


async def test_get_lock_ended_lock_returns_none(service: LoginLockService) -> None:
    await create_login_lock(locked_until=datetime.now(UTC) - timedelta(seconds=1))

    assert await service.get_lock(EMAIL, IP) is None


async def test_clear_failures_after_correct_password_starts_count_again(
    service: LoginLockService,
) -> None:
    await create_login_failures(4)

    await service.clear_failures(EMAIL.upper())
    result = await service.record_failure(EMAIL, None, IP)

    assert result is None
    assert await service.repository.count_failures(EMAIL) == 1
