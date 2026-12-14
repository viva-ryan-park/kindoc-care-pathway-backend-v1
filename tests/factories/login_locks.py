from datetime import UTC, datetime, timedelta

from app.db.models import LoginFailure, LoginLock
from app.enums.login_locks import LoginLockScope

EMAIL = "kim@kindoc.care"
IP = "203.0.113.7"


async def create_login_failures(
    count: int,
    *,
    ago: timedelta = timedelta(minutes=1),
    email: str = EMAIL,
    ip_address: str = IP,
) -> None:
    """지금보다 ago 만큼 앞선 시각의 실패를 count 개 저장한다 (통합 테스트용)."""
    failed_at = datetime.now(UTC) - ago
    for _ in range(count):
        await LoginFailure.create(email=email, ip_address=ip_address, failed_at=failed_at)


async def create_login_lock(
    *,
    scope: LoginLockScope = LoginLockScope.EMAIL,
    locked_until: datetime | None = None,
    email: str = EMAIL,
    ip_address: str | None = None,
) -> LoginLock:
    """잠금 하나를 저장한다 (통합 테스트용). locked_until 이 비면 관리자가 풀 때까지다."""
    return await LoginLock.create(
        email=email, scope=scope, ip_address=ip_address, locked_until=locked_until
    )
