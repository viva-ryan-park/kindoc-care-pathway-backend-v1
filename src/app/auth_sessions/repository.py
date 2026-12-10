from datetime import datetime

from tortoise.expressions import Q

from app.auth_sessions.schemas import (
    AuthSessionCreateData,
    LoginFailureCreateData,
    LoginLockCreateData,
)
from app.db.models import AuthSession, LoginFailure, LoginLock
from app.enums.auth_sessions import LoginLockScope, SessionRevokeReason


class AuthSessionRepository:
    async def get_auth_session_with_account(self, session_id: int) -> AuthSession | None:
        """요청마다 부른다. 계정 상태를 함께 보려고 계정을 조인한다."""
        return await AuthSession.get_or_none(id=session_id).select_related("account")

    async def get_auth_session_by_refresh_token_hash(
        self, refresh_token_hash: str
    ) -> AuthSession | None:
        return await AuthSession.get_or_none(refresh_token_hash=refresh_token_hash)

    async def get_auth_session_by_previous_refresh_token_hash(
        self, refresh_token_hash: str
    ) -> AuthSession | None:
        return await AuthSession.get_or_none(previous_refresh_token_hash=refresh_token_hash)

    async def exists_active_auth_session(self, account_id: int, now: datetime) -> bool:
        return await AuthSession.filter(
            account_id=account_id, revoked_at__isnull=True, expires_at__gt=now
        ).exists()

    async def create_auth_session(self, data: AuthSessionCreateData) -> AuthSession:
        return await AuthSession.create(
            account_id=data.account_id,
            refresh_token_hash=data.refresh_token_hash,
            expires_at=data.expires_at,
            ip_address=data.ip_address,
            user_agent=data.user_agent,
        )

    async def update_refresh_token_hash(
        self, session_id: int, current_hash: str, new_hash: str, expires_at: datetime
    ) -> bool:
        """현재 해시가 그대로일 때만 바꾼다. 동시에 들어온 두 갱신 요청 중 하나만 성공한다.

        세션이 끝나는 시각도 함께 저장한다 (연장하지 않으면 원래 값).
        """
        updated_count = await AuthSession.filter(
            id=session_id, refresh_token_hash=current_hash, revoked_at__isnull=True
        ).update(
            refresh_token_hash=new_hash,
            previous_refresh_token_hash=current_hash,
            expires_at=expires_at,
        )
        return updated_count == 1

    async def update_revoked(
        self, session_id: int, revoked_at: datetime, reason: SessionRevokeReason
    ) -> None:
        await AuthSession.filter(id=session_id, revoked_at__isnull=True).update(
            revoked_at=revoked_at, revoked_reason=reason
        )

    async def update_revoked_for_account(
        self, account_id: int, revoked_at: datetime, reason: SessionRevokeReason
    ) -> None:
        """그 계정의 끝나지 않은 세션을 모두 끝낸다."""
        await AuthSession.filter(account_id=account_id, revoked_at__isnull=True).update(
            revoked_at=revoked_at, revoked_reason=reason
        )

    async def get_active_login_lock(
        self, email: str, ip_address: str | None, now: datetime
    ) -> LoginLock | None:
        """이 아이디·IP 에 걸린 잠금 중 가장 늦게 풀리는 것. 없으면 None."""
        scope_filter = Q(scope=LoginLockScope.EMAIL)
        if ip_address is not None:
            scope_filter |= Q(scope=LoginLockScope.EMAIL_AND_IP, ip_address=ip_address)
        return (
            await LoginLock.filter(scope_filter, email=email, locked_until__gt=now)
            .order_by("-locked_until")
            .first()
        )

    async def find_locked_emails(self, emails: list[str], now: datetime) -> set[str]:
        """emails 중 지금 잠금이 걸린 아이디. IP 하나에만 걸린 잠금도 잠긴 것으로 본다."""
        if not emails:
            return set()
        locks = await LoginLock.filter(email__in=emails, locked_until__gt=now)
        return {lock.email for lock in locks}

    async def create_login_lock(self, data: LoginLockCreateData) -> LoginLock:
        return await LoginLock.create(
            email=data.email,
            scope=data.scope,
            ip_address=data.ip_address,
            locked_until=data.locked_until,
        )

    async def create_login_failure(self, data: LoginFailureCreateData) -> None:
        await LoginFailure.create(
            email=data.email,
            account_id=data.account_id,
            ip_address=data.ip_address,
            failed_at=data.failed_at,
        )

    async def count_login_failures(
        self, email: str, since: datetime, ip_address: str | None = None
    ) -> int:
        """since 보다 뒤의 실패 수. ip_address 를 주면 그 IP 의 실패만 센다."""
        query = LoginFailure.filter(email=email, failed_at__gt=since)
        if ip_address is not None:
            query = query.filter(ip_address=ip_address)
        return await query.count()

    async def delete_login_failures(self, email: str) -> None:
        await LoginFailure.filter(email=email).delete()
