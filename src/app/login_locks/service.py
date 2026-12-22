"""로그인 잠금 (보안 점검표 IA-07).

실패 수는 입력한 이메일(소문자) 기준으로 센다. 없는 아이디도 똑같이 세고 똑같이 잠가
계정이 있는지 드러나지 않게 한다. 규칙 세 가지 (횟수·시간은 설정, 괄호는 기본값):

- 같은 IP 에서 최근 (10분) 안에 (5번) 실패하면 그 IP 에서만 (10분) 잠근다.
- IP 와 상관없이 최근 (30분) 안에 (10번) 실패하면 어디서든 (30분) 잠근다.
- 비밀번호를 맞히지 않고 실패가 (20번) 쌓이면 관리자가 풀 때까지 잠근다.
  (30일)이 지난 실패는 지우므로 "(30일) 안에 (20번)"이다.
"""

import math
from datetime import UTC, datetime, timedelta

from app.core.config import Settings
from app.enums.login_locks import LoginLockScope
from app.login_locks.repository import LoginLockRepository
from app.login_locks.schemas import LoginFailureCreateData, LoginLockCreateData, LoginLockState

_UNKNOWN_IP = "unknown"


def _normalize(email: str, ip_address: str | None) -> tuple[str, str]:
    # 대소문자를 섞어 입력해도 같은 아이디로 센다.
    return email.lower(), ip_address or _UNKNOWN_IP


def _state(scope: LoginLockScope, locked_until: datetime | None, now: datetime) -> LoginLockState:
    if locked_until is None:
        return LoginLockState(scope=scope, locked_until=None, retry_after_minutes=None)
    minutes = max(1, math.ceil((locked_until - now).total_seconds() / 60))
    return LoginLockState(scope=scope, locked_until=locked_until, retry_after_minutes=minutes)


class LoginLockService:
    def __init__(self, repository: LoginLockRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings

    async def get_lock(self, email: str, ip_address: str | None) -> LoginLockState | None:
        """지금 걸린 잠금. 없으면 None. 비밀번호를 확인하기 전에 부른다.

        여럿이면 관리자가 풀 때까지 가는 잠금, 그다음 가장 늦게 풀리는 잠금을 고른다.
        """
        email, ip_address = _normalize(email, ip_address)
        now = datetime.now(UTC)
        locks = await self.repository.get_active_locks(email, ip_address, now)
        if not locks:
            return None
        lock = max(locks, key=lambda item: item.locked_until or datetime.max.replace(tzinfo=UTC))
        return _state(lock.scope, lock.locked_until, now)

    async def record_failure(
        self, email: str, account_id: int | None, ip_address: str | None
    ) -> LoginLockState | None:
        """실패를 남기고, 이번 실패로 잠금이 걸렸으면 그 잠금을 돌려준다.

        실패 행을 넣은 뒤에 센다. 동시에 들어온 실패 중 마지막으로 센 요청은 앞선 행을 모두 보므로
        한도를 넘고도 잠기지 않는 일이 없다. 둘이 함께 넘어 잠금 행이 둘 생겨도 판정은 같다.
        한 번에 여러 규칙에 닿으면 가장 넓은 잠금 하나만 건다.
        """
        email, ip_address = _normalize(email, ip_address)
        settings = self.settings
        now = datetime.now(UTC)
        retention = timedelta(days=settings.login_failure_retention_days)
        await self.repository.delete_stale(failed_before=now - retention, now=now)
        await self.repository.create_failure(
            LoginFailureCreateData(
                email=email, account_id=account_id, ip_address=ip_address, failed_at=now
            )
        )

        lock: LoginLockCreateData | None = None
        email_window = timedelta(seconds=settings.login_lock_email_window_seconds)
        ip_window = timedelta(seconds=settings.login_lock_ip_window_seconds)
        if (
            await self.repository.count_failures(email)
            >= settings.login_lock_consecutive_fail_limit
        ):
            lock = LoginLockCreateData(
                email=email,
                scope=LoginLockScope.CONSECUTIVE_FAILURES,
                ip_address=None,
                locked_until=None,
            )
        elif (
            await self.repository.count_failures(email, since=now - email_window)
            >= settings.login_lock_email_fail_limit
        ):
            lock = LoginLockCreateData(
                email=email,
                scope=LoginLockScope.EMAIL,
                ip_address=None,
                locked_until=now + timedelta(seconds=settings.login_lock_email_lock_seconds),
            )
        elif (
            await self.repository.count_failures(
                email, since=now - ip_window, ip_address=ip_address
            )
            >= settings.login_lock_ip_fail_limit
        ):
            lock = LoginLockCreateData(
                email=email,
                scope=LoginLockScope.EMAIL_AND_IP,
                ip_address=ip_address,
                locked_until=now + timedelta(seconds=settings.login_lock_ip_lock_seconds),
            )
        if lock is None:
            return None
        await self.repository.create_lock(lock)
        return _state(lock.scope, lock.locked_until, now)

    async def clear_failures(self, email: str) -> None:
        """비밀번호가 맞았을 때 그 이메일의 실패를 모두 지운다. 내역은 감사 기록에 남는다."""
        await self.repository.delete_failures(email.lower())

    async def find_locked_emails(self, emails: list[str]) -> set[str]:
        """이메일 가운데 지금 잠금이 걸린 것 (소문자로 돌려준다).

        계정 목록·상세의 잠금 표시에 쓴다. 세 잠금을 모두 본다:
        관리자가 풀 때까지 가는 잠금, 끝나지 않은 계정 잠금과 IP별 잠금.
        IP별 잠금은 한 IP 만 막지만, 관리자에게 풀어 달라고 하는 사람은
        대개 그 IP 에 있어 함께 보인다.
        """
        if not emails:
            return set()
        return await self.repository.find_locked_emails(
            [email.lower() for email in emails], datetime.now(UTC)
        )

    async def find_all_locked_emails(self) -> list[str]:
        """지금 잠금이 걸린 이메일 전부 (소문자). 계정 목록의 잠금 필터에 쓴다.

        기준은 find_locked_emails 와 같다. 관리자 풀기 잠금은 실패가 쌓여야 걸리고,
        시간 잠금은 끝나면 지워지므로 많지 않다.
        """
        return await self.repository.find_all_locked_emails(datetime.now(UTC))

    async def release(self, email: str) -> None:
        """관리자가 잠금을 푼다. 그 이메일의 잠금(시간 잠금 포함)과 실패를 모두 지운다."""
        email = email.lower()
        await self.repository.delete_locks(email)
        await self.repository.delete_failures(email)
