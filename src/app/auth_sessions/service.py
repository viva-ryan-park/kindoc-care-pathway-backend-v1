"""로그인, 토큰 갱신, 로그아웃, 요청마다 로그인 사용자 확인 (SFR-001, 보안 준수 기준 SS-01~08)."""

from datetime import UTC, datetime, timedelta
from typing import NoReturn

from tortoise.transactions import in_transaction

from app.accounts.schemas import AccountResponse, TotpRegistrationData
from app.accounts.service import AccountService
from app.audit_logs.schemas import AuditEntry
from app.audit_logs.service import AuditLogService
from app.auth_sessions.exceptions import (
    AccountInactiveError,
    AccountStoppedError,
    CurrentPasswordMismatchError,
    DuplicateSessionError,
    LoginFailedError,
    LoginLockedError,
    PasswordChangeRequiredError,
    RefreshAccountStoppedError,
    RefreshSessionExpiredError,
    SessionExpiredError,
    SessionReplacedError,
    TotpAlreadyRegisteredError,
    TotpConfirmFailedError,
    TotpInvalidError,
    TotpRequiredError,
    TotpSetupRequiredError,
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
    PasswordChangeRequest,
    TokenResponse,
    TotpConfirmRequest,
    TotpSetupResponse,
)
from app.core.config import Settings
from app.core.exceptions import ApiError, BusinessRuleError
from app.db.models import AuthSession
from app.enums.accounts import AccountStatus, AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.enums.auth_sessions import LoginLockScope, SessionRevokeReason
from app.lib.encryption import decrypt_text, encrypt_text
from app.lib.tokens import (
    AccessTokenClaims,
    InvalidTokenError,
    decode_access_token,
    encode_access_token,
    generate_refresh_token,
    hash_token,
)
from app.lib.totp import build_totp_uri, generate_totp_secret, verify_totp_code

# 계정 service 가 새 비밀번호를 거절한 오류 코드 → 감사 기록 이유
_NEW_PASSWORD_REJECT_REASONS = {
    "PASSWORD_POLICY_VIOLATION": AuditReason.POLICY_VIOLATED,
    "PASSWORD_REUSED": AuditReason.RECENTLY_USED,
}


class _TotpReusedError(Exception):
    """로그인 트랜잭션 안에서 같은 번호가 먼저 쓰인 것을 알았다. 되돌린 뒤 실패로 남기려고 쓴다."""


class AuthSessionService:
    def __init__(
        self,
        repository: AuthSessionRepository,
        account_service: AccountService,
        audit_service: AuditLogService,
        settings: Settings,
    ) -> None:
        self.repository = repository
        self.account_service = account_service
        self.audit_service = audit_service
        self.settings = settings

    async def login(self, request: LoginRequest, client: ClientInfo) -> IssuedTokens:
        now = datetime.now(UTC)
        # 잠긴 동안은 비밀번호를 확인하지 않고 거절한다. 맞는 비밀번호도 거절한다 (LG-02).
        lock = await self.repository.get_active_login_lock(request.email, client.ip_address, now)
        if lock is not None:
            await self._record(
                AuditEvent.LOGIN_REJECTED,
                client,
                reason=AuditReason.LOCKED,
                account_id=await self.account_service.get_account_id_by_email(request.email),
                login_email=request.email,
            )
            raise LoginLockedError(lock.locked_until)

        account = await self.account_service.verify_credentials(request.email, request.password)
        if account is None:
            await self._record_login_failure(request.email, client, now)
        if account.status != AccountStatus.ACTIVE:
            await self._record(
                AuditEvent.LOGIN_REJECTED,
                client,
                reason=AuditReason.ACCOUNT_STOPPED,
                account_id=account.id,
                login_email=request.email,
            )
            raise AccountStoppedError()
        if now - account.last_active_at > timedelta(days=self.settings.account_inactive_days):
            # 세션은 로그인 뒤 연장 1회당 몇 시간만 가고 로그인 때 마지막 로그인 시각이 바뀌므로,
            # 갱신·연장에서는 이 기간에 걸릴 수 없다. 로그인에서만 확인한다 (SS-03).
            await self._record(
                AuditEvent.LOGIN_REJECTED,
                client,
                reason=AuditReason.ACCOUNT_INACTIVE,
                account_id=account.id,
                login_email=request.email,
            )
            raise AccountInactiveError()
        totp_step = await self._verify_login_totp(account, request, client, now)
        # 비밀번호와 2차 인증 번호가 모두 맞았으므로 지난 실패는 더 세지 않는다.
        # 비밀번호만 맞았을 때 지우면, 비밀번호를 아는 사람이 번호를 끝없이 넣어 볼 수 있다.
        await self.repository.delete_login_failures(request.email)

        refresh_token = generate_refresh_token()
        try:
            async with in_transaction():
                # 같은 계정의 로그인을 차례로 처리한다. 잠그지 않으면 동시에 들어온 두 로그인이
                # 모두 "세션 없음"으로 보고 세션을 두 개 만든다.
                await self.account_service.lock_account(account.id)
                has_previous_session = await self.repository.exists_active_auth_session(
                    account.id, now
                )
                if has_previous_session and not request.end_previous_session:
                    raise DuplicateSessionError()
                # 번호는 로그인이 끝날 때 쓴 것으로 남긴다. 중복 로그인 확인 뒤 같은 번호로 다시
                # 보낼 수 있게 한다. 계정 행을 잠근 뒤라 같은 번호의 동시 로그인은 하나만 통과한다.
                if totp_step is not None and not await self.account_service.record_totp_use(
                    account.id, totp_step
                ):
                    raise _TotpReusedError()
                if has_previous_session:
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
                # 세션과 같은 트랜잭션에 남긴다. 기록이 실패하면 로그인도 되지 않는다.
                await self._record(
                    AuditEvent.LOGIN_SUCCEEDED,
                    client,
                    reason=AuditReason.NEW_LOGIN if has_previous_session else None,
                    account_id=account.id,
                    login_email=request.email,
                    is_self_action=True,
                )
                if totp_step is not None:
                    await self._record(
                        AuditEvent.TOTP_VERIFIED, client, account_id=account.id, is_self_action=True
                    )
        except _TotpReusedError:
            await self._record_login_failure(
                request.email,
                client,
                now,
                event=AuditEvent.TOTP_FAILED,
                reason=AuditReason.TOTP_REUSED,
                error=TotpInvalidError(),
            )
        except DuplicateSessionError:
            # 트랜잭션이 되돌려진 뒤에 남긴다. 안에서 남기면 함께 사라진다.
            await self._record(
                AuditEvent.LOGIN_REJECTED,
                client,
                reason=AuditReason.DUPLICATE_SESSION,
                account_id=account.id,
                login_email=request.email,
            )
            raise
        return self._issue_tokens(session, account, refresh_token, now)

    async def refresh(self, refresh_token: str | None, client: ClientInfo) -> IssuedTokens:
        """새 액세스 토큰을 주고 리프레시 토큰을 바꾼다. 세션이 끝나는 시각은 늘리지 않는다."""
        return await self._rotate(refresh_token, client, is_extending=False)

    async def extend(self, refresh_token: str | None, client: ClientInfo) -> IssuedTokens:
        """로그인을 연장한다. 세션이 끝나는 시각을 지금부터 세션 시간만큼 뒤로 늘린다 (SS-01).

        사용자가 연장 안내에서 직접 확인할 때만 부른다. 리프레시 토큰도 새로 바꾼다.
        """
        return await self._rotate(refresh_token, client, is_extending=True)

    async def _rotate(
        self, refresh_token: str | None, client: ClientInfo, *, is_extending: bool
    ) -> IssuedTokens:
        if not refresh_token:
            # 쿠키 없이 온 요청은 남기지 않는다. 시도한 토큰이 없다 (로그인 전 화면 등).
            raise SessionExpiredError()
        now = datetime.now(UTC)
        current_hash = hash_token(refresh_token)
        session = await self.repository.get_auth_session_by_refresh_token_hash(current_hash)
        if session is None:
            reused_session = await self._revoke_if_reused(current_hash, now)
            if reused_session is not None:
                await self._fail_refresh(
                    AuditReason.REUSE_DETECTED, reused_session.account_id, client
                )
            await self._fail_refresh(AuditReason.SESSION_EXPIRED, None, client)
        if session.revoked_reason == SessionRevokeReason.NEW_LOGIN:
            await self._fail_refresh(AuditReason.SESSION_REPLACED, session.account_id, client)
        if not _is_active_session(session, now):
            await self._fail_refresh(AuditReason.SESSION_EXPIRED, session.account_id, client)

        account = await self.account_service.get_account(session.account_id)
        if account.status != AccountStatus.ACTIVE:
            await self._fail_refresh(AuditReason.ACCOUNT_STOPPED, account.id, client)

        new_refresh_token = generate_refresh_token()
        expires_at = (
            now + timedelta(hours=self.settings.session_hours)
            if is_extending
            else session.expires_at
        )
        async with in_transaction():
            is_updated = await self.repository.update_refresh_token_hash(
                session.id, current_hash, hash_token(new_refresh_token), expires_at
            )
            # 연장만 남긴다. 갱신은 1시간마다 저절로 일어나므로 실패만 남긴다.
            if is_updated and is_extending:
                await self._record(
                    AuditEvent.SESSION_EXTENDED, client, account_id=account.id, is_self_action=True
                )
        if not is_updated:
            # 같은 토큰으로 다른 요청이 먼저 갱신했다. 쿠키를 지우지 않는 예외로 알린다.
            # 지우면 이 응답이 늦게 도착할 때 먼저 성공한 요청이 준 새 쿠키까지 지워진다.
            await self._record(
                AuditEvent.REFRESH_FAILED,
                client,
                reason=AuditReason.SESSION_EXPIRED,
                account_id=account.id,
            )
            raise SessionExpiredError()
        session.expires_at = expires_at
        return self._issue_tokens(session, account, new_refresh_token, now)

    async def logout(self, current_account: CurrentAccount, client: ClientInfo) -> None:
        async with in_transaction():
            await self.repository.update_revoked(
                current_account.session_id, datetime.now(UTC), SessionRevokeReason.LOGOUT
            )
            await self._record(
                AuditEvent.LOGOUT,
                client,
                account_id=current_account.account_id,
                is_self_action=True,
            )

    async def start_totp_setup(self, current_account: CurrentAccount) -> TotpSetupResponse:
        """새 2차 인증 비밀값과 등록 주소를 준다. 아무것도 저장하지 않는다.

        사용자가 앱에 등록하고 번호를 입력하면 confirm_totp 로 비밀값과 번호를 함께 받는다.
        서버가 등록 중인 상태를 들고 있지 않게 한다.
        """
        if current_account.is_totp_registered:
            raise TotpAlreadyRegisteredError()
        account = await self.account_service.get_account(current_account.account_id)
        secret = generate_totp_secret()
        return TotpSetupResponse(
            secret=secret,
            otpauth_uri=build_totp_uri(secret, account.email, self.settings.totp_issuer),
        )

    async def confirm_totp(
        self, current_account: CurrentAccount, request: TotpConfirmRequest, client: ClientInfo
    ) -> None:
        """번호가 그 비밀값으로 만든 것이면 비밀값을 암호화해 저장한다 (LG-03, LG-04).

        번호가 맞아야 저장하므로, 사용자가 앱에 제대로 등록했는지 확인한 뒤에만 켜진다.
        """
        if current_account.is_totp_registered:
            raise TotpAlreadyRegisteredError()
        now = datetime.now(UTC)
        used_step = verify_totp_code(request.secret, request.code, now, None)
        if used_step is None:
            raise TotpConfirmFailedError()
        data = TotpRegistrationData(
            account_id=current_account.account_id,
            totp_secret_encrypted=encrypt_text(
                request.secret, self.settings.totp_encryption_key.get_secret_value()
            ),
            registered_at=now,
            used_step=used_step,
        )
        async with in_transaction():
            # 같은 계정의 등록이 동시에 오면 먼저 들어간 하나만 저장된다.
            if not await self.account_service.register_totp(data):
                raise TotpAlreadyRegisteredError()
            await self._record(
                AuditEvent.TOTP_REGISTERED,
                client,
                account_id=current_account.account_id,
                is_self_action=True,
            )

    async def change_password(
        self, current_account: CurrentAccount, request: PasswordChangeRequest, client: ClientInfo
    ) -> None:
        """현재 비밀번호를 확인하고 바꾼다.

        바꾸면 이 세션을 포함해 그 계정의 세션을 모두 끝낸다 (PW-04).

        현재 비밀번호 실패는 로그인 실패와 같은 횟수로 센다. 화면을 가로챈 사람이 현재 비밀번호를
        끝없이 넣어 볼 수 없게 한다 (LG-02). 잠긴 동안은 맞는 비밀번호도 거절한다.
        """
        now = datetime.now(UTC)
        account_id = current_account.account_id
        email = (await self.account_service.get_account(account_id)).email
        lock = await self.repository.get_active_login_lock(email, client.ip_address, now)
        if lock is not None:
            await self._record(
                AuditEvent.CREDENTIAL_CHANGE_FAILED,
                client,
                reason=AuditReason.LOCKED,
                account_id=account_id,
                is_self_action=True,
            )
            raise LoginLockedError(lock.locked_until)
        if await self.account_service.verify_credentials(email, request.current_password) is None:
            await self._record_login_failure(
                email,
                client,
                now,
                event=AuditEvent.CREDENTIAL_CHANGE_FAILED,
                reason=AuditReason.WRONG_CREDENTIAL,
                error=CurrentPasswordMismatchError(),
            )
        try:
            async with in_transaction():
                await self.account_service.change_password(
                    account_id,
                    request.new_password,
                    history_count=self.settings.password_history_count,
                    changed_at=now,
                )
                await self.repository.update_revoked_for_account(
                    account_id, now, SessionRevokeReason.CREDENTIAL_CHANGED
                )
                await self._record(
                    AuditEvent.CREDENTIAL_CHANGED,
                    client,
                    account_id=account_id,
                    is_self_action=True,
                )
        except BusinessRuleError as error:
            # 새 비밀번호를 계정 service 가 거절했다. 트랜잭션이 되돌려진 뒤에 남긴다.
            # 다른 도메인의 예외 클래스는 import 하지 않으므로 오류 코드로 이유를 고른다 (규약 §2).
            await self._record(
                AuditEvent.CREDENTIAL_CHANGE_FAILED,
                client,
                reason=_NEW_PASSWORD_REJECT_REASONS.get(error.code),
                account_id=account_id,
                is_self_action=True,
            )
            raise

    async def authenticate(
        self,
        access_token: str | None,
        *,
        is_password_change_allowed: bool = False,
        is_totp_setup_allowed: bool = False,
    ) -> CurrentAccount:
        """요청마다 부른다. 토큰 서명·만료를 보고, 세션과 계정 상태를 DB 에서 다시 확인한다.

        로그아웃한 세션의 토큰은 만료 전이라도 거절한다 (SS-04).
        계정을 쓸 수 있게 하는 단계가 남았으면 그 단계를 먼저 하게 막는다. 순서는 비밀번호 변경
        (PASSWORD_CHANGE_REQUIRED, PW-05) → 관리자 2차 인증 등록(TOTP_SETUP_REQUIRED, LG-03)이다.
        is_password_change_allowed: 비밀번호 변경·로그아웃처럼 바꾸기 전에도 써야 하는 API 만 True.
        is_totp_setup_allowed: 2차 인증 등록·비밀번호 변경·로그아웃처럼
            등록 전에도 써야 하는 API 만 True.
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
        current_account = CurrentAccount(
            account_id=session.account.id,
            session_id=session.id,
            account_type=session.account.account_type,
            center_id=session.account.center_id,
            is_totp_registered=session.account.totp_registered_at is not None,
            is_password_change_required=session.account.password_change_required,
        )
        if not is_password_change_allowed and current_account.is_password_change_required:
            raise PasswordChangeRequiredError()
        if (
            not is_totp_setup_allowed
            and current_account.account_type == AccountType.ADMIN
            and not current_account.is_totp_registered
        ):
            raise TotpSetupRequiredError()
        return current_account

    async def find_locked_emails(self, emails: list[str]) -> set[str]:
        """emails 중 지금 로그인 잠금이 걸린 아이디. 관리자 계정 관리 화면에서 쓴다."""
        return await self.repository.find_locked_emails(emails, datetime.now(UTC))

    async def _verify_login_totp(
        self, account: AccountResponse, request: LoginRequest, client: ClientInfo, now: datetime
    ) -> int | None:
        """2차 인증을 등록한 계정이면 번호를 확인하고 그 시간 구간을 돌려준다 (LG-03).

        등록하지 않은 계정은 None. 번호가 없으면 TOTP_REQUIRED(실패로 세지 않는다),
        틀렸거나 이미 쓴 구간이면 로그인 실패로 세고 TOTP_INVALID 또는 LOGIN_LOCKED.
        """
        if not account.is_totp_registered:
            return None
        if request.totp_code is None:
            raise TotpRequiredError()
        credential = await self.account_service.get_totp_credential(account.id)
        if credential is None:
            # 비밀번호 확인과 이 조회 사이에 2차 인증이 재설정되었다. 처음부터 다시 로그인한다.
            raise LoginFailedError()
        secret = decrypt_text(
            credential.totp_secret_encrypted, self.settings.totp_encryption_key.get_secret_value()
        )
        step = verify_totp_code(secret, request.totp_code, now, credential.last_used_step)
        if step is None:
            await self._record_login_failure(
                request.email,
                client,
                now,
                event=AuditEvent.TOTP_FAILED,
                reason=AuditReason.WRONG_TOTP_CODE,
                error=TotpInvalidError(),
            )
        return step

    async def _record_login_failure(
        self,
        email: str,
        client: ClientInfo,
        now: datetime,
        *,
        event: AuditEvent = AuditEvent.LOGIN_FAILED,
        reason: AuditReason | None = None,
        error: ApiError | None = None,
    ) -> NoReturn:
        """실패를 남기고, 정해진 횟수를 넘으면 잠근 뒤 LOGIN_LOCKED, 아니면 error 를 던진다.

        로그인 비밀번호, 2차 인증 번호, 비밀번호 변경의 현재 비밀번호 실패를
        같은 횟수로 센다 (LG-02).
        event·reason·error 를 주지 않으면 로그인 아이디·비밀번호 실패다
        (reason 은 없는 아이디인지 틀린 비밀번호인지, error 는 LOGIN_FAILED).

        잠금 시작 시각까지의 실패는 다음 계산에 넣지 않는다 (since 보다 뒤만 센다).
        풀리자마자 같은 실패로 다시 잠기지 않게 한다.
        """
        settings = self.settings
        account_id = await self.account_service.get_account_id_by_email(email)
        await self.repository.create_login_failure(
            LoginFailureCreateData(
                email=email, account_id=account_id, ip_address=client.ip_address, failed_at=now
            )
        )
        if reason is None:
            reason = (
                AuditReason.UNKNOWN_EMAIL if account_id is None else AuditReason.WRONG_CREDENTIAL
            )
        await self._record(event, client, reason=reason, account_id=account_id, login_email=email)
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
            raise error or LoginFailedError()
        await self.repository.create_login_lock(lock)
        await self._record(
            AuditEvent.LOGIN_LOCKED,
            client,
            reason=AuditReason(lock.scope.value),
            account_id=account_id,
            login_email=email,
        )
        raise LoginLockedError(lock.locked_until)

    async def _revoke_if_reused(self, refresh_token_hash: str, now: datetime) -> AuthSession | None:
        """이미 바꾼 이전 토큰이 다시 들어오면 토큰이 새어 나간 것으로 보고 세션을 끝낸다.

        끝낸 세션을 돌려준다. 이전 토큰이 아니면 None.
        """
        session = await self.repository.get_auth_session_by_previous_refresh_token_hash(
            refresh_token_hash
        )
        if session is not None:
            await self.repository.update_revoked(
                session.id, now, SessionRevokeReason.REUSE_DETECTED
            )
        return session

    async def _fail_refresh(
        self, reason: AuditReason, account_id: int | None, client: ClientInfo
    ) -> NoReturn:
        """갱신·연장 실패를 남기고 그 이유에 맞는 예외를 던진다.

        모두 이 리프레시 토큰으로는 다시 해도 되지 않는 실패라 응답이 쿠키를 지운다 (SS-05).
        """
        await self._record(AuditEvent.REFRESH_FAILED, client, reason=reason, account_id=account_id)
        if reason == AuditReason.SESSION_REPLACED:
            raise SessionReplacedError()
        if reason == AuditReason.ACCOUNT_STOPPED:
            raise RefreshAccountStoppedError()
        raise RefreshSessionExpiredError()

    async def _record(
        self,
        event: AuditEvent,
        client: ClientInfo,
        *,
        reason: AuditReason | None = None,
        account_id: int | None = None,
        login_email: str | None = None,
        is_self_action: bool = False,
    ) -> None:
        """인증 사건을 감사 기록으로 남긴다 (AU-01). 비밀번호·토큰은 넘기지 않는다 (AU-02).

        is_self_action: 로그인·로그아웃·연장처럼 그 계정 본인이 한 행동이면 행위자도 그 계정이다.
        """
        await self.audit_service.record(
            AuditEntry(
                event=event,
                reason=reason,
                actor_account_id=account_id if is_self_action else None,
                target_account_id=account_id,
                login_email=login_email,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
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
