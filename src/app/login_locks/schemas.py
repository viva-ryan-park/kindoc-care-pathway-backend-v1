from dataclasses import dataclass
from datetime import datetime

from app.enums.login_locks import LoginLockScope


@dataclass(frozen=True)
class LoginLockState:
    """지금 걸려 있는 잠금. 여럿이면 가장 오래 가는 것 하나다.

    retry_after_minutes 는 남은 분(올림, 최소 1)이다. 관리자가 풀 때까지 가는 잠금이면 비어 있다.
    """

    scope: LoginLockScope
    locked_until: datetime | None
    retry_after_minutes: int | None


@dataclass(frozen=True)
class LoginFailureCreateData:
    """service → repository 전달용."""

    email: str
    account_id: int | None
    ip_address: str
    failed_at: datetime


@dataclass(frozen=True)
class LoginLockCreateData:
    """service → repository 전달용."""

    email: str
    scope: LoginLockScope
    ip_address: str | None
    locked_until: datetime | None
