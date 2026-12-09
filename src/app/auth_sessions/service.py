"""로그인, 토큰 갱신, 로그아웃, 요청마다 로그인 사용자 확인 (SFR-001, 보안 준수 기준 SS-01~08)."""

from datetime import UTC, datetime, timedelta
from typing import NoReturn

from tortoise.transactions import in_transaction

from app.accounts.schemas import AccountResponse
from app.accounts.service import AccountService
from app.auth_sessions.exceptions import (
    AccountStoppedError,
    DuplicateSessionError,
    LoginFailedError,
    LoginLockedError,
    SessionExpiredError,
    SessionReplacedError,
    UnauthenticatedError,
)
from app.auth_sessions.repository import AuthSessionRepository
from app.auth_sessions.schemas import (
    AuthSessionCreateData,
    ClientInfo,
    CurrentAccount,
    IssuedTokens,
    LoginFailureCreateData,
    LoginLockCreateData,
    LoginRequest,
    TokenResponse,
)
from app.core.config import Settings
from app.db.models import AuthSession
from app.enums.accounts import AccountStatus
from app.enums.auth_sessions import LoginLockScope, SessionRevokeReason
from app.lib.tokens import (
    AccessTokenClaims,
    InvalidTokenError,
    decode_access_token,
    encode_access_token,
    generate_refresh_token,
    hash_token,
)


class AuthSessionService:
    def __init__(
        self,
        repository: AuthSessionRepository,
        account_service: AccountService,
        settings: Settings,
    ) -> None:
        self.repository = repository
        self.account_service = account_service
        self.settings = settings

    async def login(self, request: LoginRequest, client: ClientInfo) -> IssuedTokens:
        now = datetime.now(UTC)
        # 잠긴 동안은 비밀번호를 확인하지 않고 거절한다. 맞는 비밀번호도 거절한다 (LG-02).
        lock = await self.repository.get_active_login_lock(request.email, client.ip_address, now)
        if lock is not None:
            raise LoginLockedError(lock.locked_until)

        account = await self.account_service.verify_credentials(request.email, request.password)
        if account is None:
            await self._record_login_failure(request.email, client, now)
        # 비밀번호가 맞았으므로 지난 실패는 더 세지 않는다.
        await self.repository.delete_login_failures(request.email)
        if account.status != AccountStatus.ACTIVE:
            raise AccountStoppedError()

        refresh_token = generate_refresh_token()
        async with in_transaction():
            # 같은 계정의 로그인을 차례로 처리한다. 잠그지 않으면 동시에 들어온 두 로그인이
            # 모두 "세션 없음"으로 보고 세션을 두 개 만든다.
            await self.account_service.lock_account(account.id)
            if await self.repository.exists_active_auth_session(account.id, now):
                if not request.end_previous_session:
                    raise DuplicateSessionError()
                await self.repository.update_revoked_for_account(
                    account.id, now, SessionRevokeReason.NEW_LOGIN
                )
            session = await self.repository.create_auth_session(
                AuthSessionCreateData(
                    account_id=account.id,
                    refresh_token_hash=hash_token(refresh_token),
                    expires_at=now + timedelta(hours=self.settings.session_hours),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )
            await self.account_service.record_login(account.id, now)
        return self._issue_tokens(session, account, refresh_token, now)

    async def refresh(self, refresh_token: str | None) -> IssuedTokens:
        """새 액세스 토큰을 주고 리프레시 토큰을 바꾼다. 세션이 끝나는 시각은 늘리지 않는다."""
        return await self._rotate(refresh_token, is_extending=False)

    async def extend(self, refresh_token: str | None) -> IssuedTokens:
        """로그인을 연장한다. 세션이 끝나는 시각을 지금부터 세션 시간만큼 뒤로 늘린다 (SS-01).

        사용자가 연장 안내에서 직접 확인할 때만 부른다. 리프레시 토큰도 새로 바꾼다.
        """
        return await self._rotate(refresh_token, is_extending=True)

    async def _rotate(self, refresh_token: str | None, *, is_extending: bool) -> IssuedTokens:
        if not refresh_token:
            raise SessionExpiredError()
        now = datetime.now(UTC)
        current_hash = hash_token(refresh_token)
        session = await self.repository.get_auth_session_by_refresh_token_hash(current_hash)
        if session is None:
            await self._revoke_if_reused(current_hash, now)
            raise SessionExpiredError()
        if session.revoked_reason == SessionRevokeReason.NEW_LOGIN:
            raise SessionReplacedError()
        if not _is_active_session(session, now):
            raise SessionExpiredError()

        account = await self.account_service.get_account(session.account_id)
        if account.status != AccountStatus.ACTIVE:
            raise AccountStoppedError()

        new_refresh_token = generate_refresh_token()
        expires_at = (
            now + timedelta(hours=self.settings.session_hours)
            if is_extending
            else session.expires_at
        )
        is_updated = await self.repository.update_refresh_token_hash(
            session.id, current_hash, hash_token(new_refresh_token), expires_at
        )
        if not is_updated:
            # 같은 토큰으로 다른 요청이 먼저 갱신했다.
            raise SessionExpiredError()
        session.expires_at = expires_at
        return self._issue_tokens(session, account, new_refresh_token, now)

    async def logout(self, current_account: CurrentAccount) -> None:
        await self.repository.update_revoked(
            current_account.session_id, datetime.now(UTC), SessionRevokeReason.LOGOUT
        )

    async def authenticate(self, access_token: str | None) -> CurrentAccount:
        """요청마다 부른다. 토큰 서명·만료를 보고, 세션과 계정 상태를 DB 에서 다시 확인한다.

        로그아웃한 세션의 토큰은 만료 전이라도 거절한다 (SS-04).
        """
        if not access_token:
            raise UnauthenticatedError()
        try:
            claims = decode_access_token(access_token, self.settings.jwt_secret.get_secret_value())
        except InvalidTokenError as error:
            raise UnauthenticatedError() from error

        session = await self.repository.get_auth_session_with_account(claims.session_id)
        if (
            session is None
            or session.account_id != claims.account_id
            or not _is_active_session(session, datetime.now(UTC))
            or session.account.status != AccountStatus.ACTIVE
        ):
            raise UnauthenticatedError()
        return CurrentAccount(
            account_id=session.account.id,
            session_id=session.id,
            account_type=session.account.account_type,
            center_id=session.account.center_id,
        )

    async def _record_login_failure(
        self, email: str, client: ClientInfo, now: datetime
    ) -> NoReturn:
        """실패를 남기고, 정해진 횟수를 넘으면 잠근 뒤 LOGIN_LOCKED, 아니면 LOGIN_FAILED 를 던진다.

        잠금 시작 시각까지의 실패는 다음 계산에 넣지 않는다 (since 보다 뒤만 센다).
        풀리자마자 같은 실패로 다시 잠기지 않게 한다.
        """
        settings = self.settings
        await self.repository.create_login_failure(
            LoginFailureCreateData(
                email=email,
                account_id=await self.account_service.get_account_id_by_email(email),
                ip_address=client.ip_address,
                failed_at=now,
            )
        )
        lock: LoginLockCreateData | None = None
        email_failure_count = await self.repository.count_login_failures(
            email, now - timedelta(minutes=settings.login_lock_email_window_minutes)
        )
        if email_failure_count >= settings.login_lock_email_failure_count:
            lock = LoginLockCreateData(
                email=email,
                scope=LoginLockScope.EMAIL,
                ip_address=None,
                locked_until=now + timedelta(minutes=settings.login_lock_email_minutes),
            )
        elif client.ip_address is not None:
            ip_failure_count = await self.repository.count_login_failures(
                email,
                now - timedelta(minutes=settings.login_lock_ip_window_minutes),
                client.ip_address,
            )
            if ip_failure_count >= settings.login_lock_ip_failure_count:
                lock = LoginLockCreateData(
                    email=email,
                    scope=LoginLockScope.EMAIL_AND_IP,
                    ip_address=client.ip_address,
                    locked_until=now + timedelta(minutes=settings.login_lock_ip_minutes),
                )
        if lock is None:
            raise LoginFailedError()
        await self.repository.create_login_lock(lock)
        raise LoginLockedError(lock.locked_until)

    async def _revoke_if_reused(self, refresh_token_hash: str, now: datetime) -> None:
        """이미 바꾼 이전 토큰이 다시 들어오면 토큰이 새어 나간 것으로 보고 세션을 끝낸다."""
        session = await self.repository.get_auth_session_by_previous_refresh_token_hash(
            refresh_token_hash
        )
        if session is not None:
            await self.repository.update_revoked(
                session.id, now, SessionRevokeReason.REUSE_DETECTED
            )

    def _issue_tokens(
        self, session: AuthSession, account: AccountResponse, refresh_token: str, now: datetime
    ) -> IssuedTokens:
        # 액세스 토큰은 세션보다 오래 살지 않는다.
        access_expires_at = min(
            now + timedelta(minutes=self.settings.access_token_minutes), session.expires_at
        )
        access_token = encode_access_token(
            AccessTokenClaims(
                account_id=account.id,
                session_id=session.id,
                account_type=account.account_type,
                center_id=account.center_id,
                issued_at=now,
                expires_at=access_expires_at,
            ),
            self.settings.jwt_secret.get_secret_value(),
        )
        return IssuedTokens(
            response=TokenResponse(
                access_token=access_token,
                access_token_expires_at=access_expires_at,
                session_expires_at=session.expires_at,
            ),
            refresh_token=refresh_token,
            refresh_cookie_max_age=max(0, int((session.expires_at - now).total_seconds())),
        )


def _is_active_session(session: AuthSession, now: datetime) -> bool:
    return session.revoked_at is None and session.expires_at > now
