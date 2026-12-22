from datetime import datetime

from tortoise.expressions import Q

from app.db.models import LoginFailure, LoginLock
from app.enums.login_locks import LoginLockScope
from app.login_locks.schemas import LoginFailureCreateData, LoginLockCreateData


class LoginLockRepository:
    async def create_failure(self, data: LoginFailureCreateData) -> None:
        await LoginFailure.create(
            email=data.email,
            account_id=data.account_id,
            ip_address=data.ip_address,
            failed_at=data.failed_at,
        )

    async def count_failures(
        self, email: str, *, since: datetime | None = None, ip_address: str | None = None
    ) -> int:
        """그 이메일의 실패 수. since 를 주면 그 뒤만, ip_address 를 주면 그 IP 만 센다."""
        query = LoginFailure.filter(email=email)
        if since is not None:
            query = query.filter(failed_at__gt=since)
        if ip_address is not None:
            query = query.filter(ip_address=ip_address)
        return await query.count()

    async def delete_failures(self, email: str) -> None:
        await LoginFailure.filter(email=email).delete()

    async def create_lock(self, data: LoginLockCreateData) -> None:
        await LoginLock.create(
            email=data.email,
            scope=data.scope,
            ip_address=data.ip_address,
            locked_until=data.locked_until,
        )

    async def get_active_locks(self, email: str, ip_address: str, now: datetime) -> list[LoginLock]:
        """그 이메일에 지금 걸린 잠금. IP별 잠금은 같은 IP 것만 고른다."""
        return await LoginLock.filter(
            Q(scope__not=LoginLockScope.EMAIL_AND_IP) | Q(ip_address=ip_address),
            Q(locked_until__isnull=True) | Q(locked_until__gt=now),
            email=email,
        )

    async def find_locked_emails(self, emails: list[str], now: datetime) -> set[str]:
        """이메일 가운데 지금 잠금이 걸린 것. IP 는 가리지 않는다."""
        locked = await LoginLock.filter(
            Q(locked_until__isnull=True) | Q(locked_until__gt=now), email__in=emails
        ).values_list("email", flat=True)
        return {str(email) for email in locked}

    async def find_all_locked_emails(self, now: datetime) -> list[str]:
        """지금 잠금이 걸린 이메일 전부. IP 는 가리지 않는다."""
        locked = (
            await LoginLock.filter(Q(locked_until__isnull=True) | Q(locked_until__gt=now))
            .distinct()
            .values_list("email", flat=True)
        )
        return [str(email) for email in locked]

    async def delete_locks(self, email: str) -> None:
        """그 이메일의 잠금을 모두 지운다 (시간이 지나면 풀리는 잠금 포함)."""
        await LoginLock.filter(email=email).delete()

    async def delete_stale(self, *, failed_before: datetime, now: datetime) -> None:
        """판정에 더는 쓰이지 않는 행을 지운다: 오래된 실패, 끝난 잠금.

        관리자가 풀 때까지 가는 잠금(locked_until 이 빈 것)은 지우지 않는다.
        """
        await LoginFailure.filter(failed_at__lt=failed_before).delete()
        await LoginLock.filter(locked_until__lte=now).delete()
