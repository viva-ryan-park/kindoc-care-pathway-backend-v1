"""LoginLockService 단위 테스트 — repository 를 mock 으로 바꿔 판정과 넘기는 값만 본다."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.core.config import Settings
from app.db.models import LoginLock
from app.enums.login_locks import LoginLockScope
from app.login_locks.repository import LoginLockRepository
from app.login_locks.schemas import LoginFailureCreateData, LoginLockCreateData, LoginLockState
from app.login_locks.service import LoginLockService
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(LoginLockRepository, instance=True)
    mock.get_active_locks.return_value = []
    return mock


def _settings(**overrides: int) -> Settings:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(
            "unit-test-only-jwt-secret-for-login-locks-" + "0" * 30
        ),  # pragma: allowlist secret
        innerpink_base_url="http://innerpink.invalid",
        innerpink_api_key=SecretStr("unit-test-only-innerpink-key"),  # pragma: allowlist secret
        ai_callback_api_key=SecretStr(
            "unit-test-only-ai-callback-key-" + "0" * 40
        ),  # pragma: allowlist secret
        ai_user_key_secret=SecretStr(
            "unit-test-only-ai-user-key-secret-" + "0" * 40
        ),  # pragma: allowlist secret
        innerpink_preview_jwt_private_key=SecretStr(TEST_PREVIEW_PRIVATE_KEY),
        totp_encryption_key=SecretStr(TEST_TOTP_ENCRYPTION_KEY),
        login_lock_ip_fail_limit=5,
        login_lock_ip_window_seconds=600,
        login_lock_ip_lock_seconds=600,
        login_lock_email_fail_limit=10,
        login_lock_email_window_seconds=1800,
        login_lock_email_lock_seconds=1800,
        login_lock_consecutive_fail_limit=20,
        login_failure_retention_days=30,
    )
    return settings.model_copy(update=overrides)


@pytest.fixture
def service(repository: AsyncMock) -> LoginLockService:
    return LoginLockService(repository, _settings())


def _counts(repository: AsyncMock, *, total: int, email: int, ip: int) -> None:
    """count_failures 가 조건마다 돌려줄 수: 전체, 최근 30분, 최근 10분 같은 IP."""

    async def count(
        _email: str, *, since: datetime | None = None, ip_address: str | None = None
    ) -> int:
        if since is None:
            return total
        return ip if ip_address is not None else email

    repository.count_failures.side_effect = count


def _saved_failure(repository: AsyncMock) -> LoginFailureCreateData:
    data: LoginFailureCreateData = repository.create_failure.await_args.args[0]
    return data


async def test_record_failure_below_limits_saves_failure_without_lock(
    service: LoginLockService, repository: AsyncMock
) -> None:
    _counts(repository, total=19, email=9, ip=4)

    result = await service.record_failure("Kim@Kindoc.Care", 5, "203.0.113.7")

    assert result is None
    failure = _saved_failure(repository)
    assert (failure.email, failure.account_id, failure.ip_address) == (
        "kim@kindoc.care",
        5,
        "203.0.113.7",
    )
    repository.create_lock.assert_not_awaited()


async def test_record_failure_counts_only_inside_windows(
    service: LoginLockService, repository: AsyncMock
) -> None:
    _counts(repository, total=0, email=0, ip=0)

    await service.record_failure("kim@kindoc.care", None, "203.0.113.7")

    failed_at = _saved_failure(repository).failed_at
    calls = {
        (call.kwargs.get("since"), call.kwargs.get("ip_address"))
        for call in repository.count_failures.await_args_list
    }
    assert calls == {
        (None, None),
        (failed_at - timedelta(minutes=30), None),
        (failed_at - timedelta(minutes=10), "203.0.113.7"),
    }


async def test_record_failure_cleans_stale_rows_before_saving(
    service: LoginLockService, repository: AsyncMock
) -> None:
    _counts(repository, total=0, email=0, ip=0)

    await service.record_failure("kim@kindoc.care", None, "203.0.113.7")

    failed_at = _saved_failure(repository).failed_at
    repository.delete_stale.assert_awaited_once_with(
        failed_before=failed_at - timedelta(days=30), now=failed_at
    )


async def test_record_failure_no_ip_counts_as_unknown(
    service: LoginLockService, repository: AsyncMock
) -> None:
    _counts(repository, total=0, email=0, ip=0)

    await service.record_failure("kim@kindoc.care", None, None)

    assert _saved_failure(repository).ip_address == "unknown"


@pytest.mark.parametrize(
    ("counts", "scope", "lock_minutes", "ip_address"),
    [
        ({"total": 5, "email": 5, "ip": 5}, LoginLockScope.EMAIL_AND_IP, 10, "203.0.113.7"),
        ({"total": 10, "email": 10, "ip": 4}, LoginLockScope.EMAIL, 30, None),
        # 한 번에 두 규칙에 닿으면 넓은 잠금 하나만 건다.
        ({"total": 10, "email": 10, "ip": 5}, LoginLockScope.EMAIL, 30, None),
    ],
)
async def test_record_failure_reaches_time_limit_locks_for_duration(
    service: LoginLockService,
    repository: AsyncMock,
    counts: dict[str, int],
    scope: LoginLockScope,
    lock_minutes: int,
    ip_address: str | None,
) -> None:
    _counts(repository, **counts)

    result = await service.record_failure("kim@kindoc.care", 5, "203.0.113.7")

    failed_at = _saved_failure(repository).failed_at
    locked_until = failed_at + timedelta(minutes=lock_minutes)
    repository.create_lock.assert_awaited_once_with(
        LoginLockCreateData(
            email="kim@kindoc.care", scope=scope, ip_address=ip_address, locked_until=locked_until
        )
    )
    assert result == LoginLockState(
        scope=scope, locked_until=locked_until, retry_after_minutes=lock_minutes
    )


@pytest.mark.parametrize(
    "counts", [{"total": 20, "email": 3, "ip": 1}, {"total": 20, "email": 10, "ip": 5}]
)
async def test_record_failure_reaches_consecutive_limit_locks_until_unlocked(
    service: LoginLockService, repository: AsyncMock, counts: dict[str, int]
) -> None:
    _counts(repository, **counts)

    result = await service.record_failure("kim@kindoc.care", 5, "203.0.113.7")

    repository.create_lock.assert_awaited_once_with(
        LoginLockCreateData(
            email="kim@kindoc.care",
            scope=LoginLockScope.CONSECUTIVE_FAILURES,
            ip_address=None,
            locked_until=None,
        )
    )
    assert result == LoginLockState(
        scope=LoginLockScope.CONSECUTIVE_FAILURES, locked_until=None, retry_after_minutes=None
    )


async def test_get_lock_no_active_lock_returns_none(
    service: LoginLockService, repository: AsyncMock
) -> None:
    result = await service.get_lock("Kim@Kindoc.Care", None)

    assert result is None
    args = repository.get_active_locks.await_args.args
    assert args[:2] == ("kim@kindoc.care", "unknown")


def _lock(scope: LoginLockScope, locked_until: datetime | None) -> LoginLock:
    return LoginLock(email="kim@kindoc.care", scope=scope, locked_until=locked_until)


async def test_get_lock_several_locks_returns_latest_ending(
    service: LoginLockService, repository: AsyncMock
) -> None:
    now = datetime.now(UTC)
    repository.get_active_locks.return_value = [
        _lock(LoginLockScope.EMAIL_AND_IP, now + timedelta(minutes=3)),
        _lock(LoginLockScope.EMAIL, now + timedelta(minutes=20, seconds=30)),
    ]

    result = await service.get_lock("kim@kindoc.care", "203.0.113.7")

    assert result is not None
    # 남은 분은 올림이다.
    assert (result.scope, result.retry_after_minutes) == (LoginLockScope.EMAIL, 21)


async def test_get_lock_with_consecutive_lock_returns_it_first(
    service: LoginLockService, repository: AsyncMock
) -> None:
    now = datetime.now(UTC)
    repository.get_active_locks.return_value = [
        _lock(LoginLockScope.EMAIL, now + timedelta(minutes=20)),
        _lock(LoginLockScope.CONSECUTIVE_FAILURES, None),
    ]

    result = await service.get_lock("kim@kindoc.care", "203.0.113.7")

    assert result == LoginLockState(
        scope=LoginLockScope.CONSECUTIVE_FAILURES, locked_until=None, retry_after_minutes=None
    )


async def test_get_lock_ending_within_a_minute_returns_one_minute(
    service: LoginLockService, repository: AsyncMock
) -> None:
    now = datetime.now(UTC)
    repository.get_active_locks.return_value = [
        _lock(LoginLockScope.EMAIL, now + timedelta(seconds=5))
    ]

    result = await service.get_lock("kim@kindoc.care", "203.0.113.7")

    assert result is not None
    assert result.retry_after_minutes == 1


async def test_clear_failures_deletes_by_lowercase_email(
    service: LoginLockService, repository: AsyncMock
) -> None:
    await service.clear_failures("Kim@Kindoc.Care")

    repository.delete_failures.assert_awaited_once_with("kim@kindoc.care")


async def test_record_failure_uses_limits_and_durations_from_settings(
    repository: AsyncMock,
) -> None:
    service = LoginLockService(
        repository, _settings(login_lock_ip_fail_limit=3, login_lock_ip_lock_seconds=300)
    )
    _counts(repository, total=3, email=3, ip=3)

    result = await service.record_failure("kim@kindoc.care", 5, "203.0.113.7")

    assert result is not None
    assert (result.scope, result.retry_after_minutes) == (LoginLockScope.EMAIL_AND_IP, 5)


async def test_find_locked_emails_lowercases_emails(
    service: LoginLockService, repository: AsyncMock
) -> None:
    repository.find_locked_emails.return_value = {"kim@kindoc.care"}

    before = datetime.now(UTC)

    result = await service.find_locked_emails(["Kim@kindoc.care", "lee@kindoc.care"])

    emails, now = repository.find_locked_emails.await_args.args
    assert emails == ["kim@kindoc.care", "lee@kindoc.care"]
    assert before <= now <= datetime.now(UTC)
    assert result == {"kim@kindoc.care"}


async def test_find_locked_emails_no_emails_skips_query(
    service: LoginLockService, repository: AsyncMock
) -> None:
    assert await service.find_locked_emails([]) == set()

    repository.find_locked_emails.assert_not_awaited()


async def test_release_deletes_locks_and_failures_of_lowercased_email(
    service: LoginLockService, repository: AsyncMock
) -> None:
    await service.release("Kim@kindoc.care")

    repository.delete_locks.assert_awaited_once_with("kim@kindoc.care")
    repository.delete_failures.assert_awaited_once_with("kim@kindoc.care")


async def test_find_all_locked_emails_returns_repository_result(
    service: LoginLockService, repository: AsyncMock
) -> None:
    repository.find_all_locked_emails.return_value = ["kim@kindoc.care"]

    before = datetime.now(UTC)

    assert await service.find_all_locked_emails() == ["kim@kindoc.care"]

    (now,) = repository.find_all_locked_emails.await_args.args
    assert before <= now <= datetime.now(UTC)
