from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import NoReturn

from tortoise.transactions import in_transaction

from app.accounts.schemas import (
    LoginAccount,
    LoginCheckOutcome,
    PasswordChangeOutcome,
    SessionAccount,
    TotpRegistrationData,
)
from app.accounts.service import AccountService
from app.audit_logs.schemas import ANONYMOUS_ACTOR, AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.exceptions import (
    AccountInactiveError,
    AccountLockedError,
    AccountManagerRequiredError,
    AccountStoppedError,
    AdminRequiredError,
    CurrentPasswordMismatchError,
    DuplicateSessionError,
    LoginFailedError,
    LoginLockedError,
    PasswordChangeRequiredError,
    PasswordReusedError,
    RefreshAccountInactiveError,
    RefreshAccountStoppedError,
    SessionExpiredError,
    SessionReplacedError,
    SessionTokenInvalidError,
    TotpAlreadyRegisteredError,
    TotpConfirmFailedError,
    TotpInvalidError,
    TotpRequiredError,
    TotpSetupRequiredError,
    UnauthenticatedError,
)
from app.auth.schemas import (
    ClientInfo,
    CurrentAccount,
    LoginRequest,
    LoginResponse,
    LoginResult,
    PasswordChangeRequest,
    TokenRefreshResponse,
    TokenRefreshResult,
    TotpConfirmRequest,
    TotpSetupResponse,
)
from app.core.config import Settings
from app.core.exceptions import ApiError
from app.db.config import DEFAULT_CONNECTION
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditReason, AuditTargetType
from app.enums.login_locks import LoginLockScope
from app.lib.encryption import decrypt_text, encrypt_text
from app.lib.tokens import (
    InvalidTokenError,
    RefreshTokenClaims,
    TokenExpiredError,
    decode_access_token,
    decode_refresh_token,
    encode_access_token,
    encode_refresh_token,
    hash_token,
)
from app.lib.totp import build_totp_uri, generate_totp_secret, verify_totp_code
from app.login_locks.schemas import LoginLockState
from app.login_locks.service import LoginLockService


class AuthService:
    def __init__(
        self,
        account_service: AccountService,
        audit_service: AuditLogService,
        login_lock_service: LoginLockService,
        settings: Settings,
    ) -> None:
        self.account_service = account_service
        self.audit_service = audit_service
        self.login_lock_service = login_lock_service
        self.settings = settings

    async def login(self, request: LoginRequest, client: ClientInfo) -> LoginResult:
        """아이디·비밀번호를 확인하고 토큰을 발급한다. 액세스·리프레시 토큰 모두 같은 시각에 끝난다.

        이미 로그인된 곳이 있으면 DuplicateSessionError.
        is_force 가 참이면 새 리프레시 토큰으로 바꿔 이전 로그인을 끝낸다.
        비밀번호와 사용 여부를 확인한 뒤에 보아, 틀린 비밀번호로는 로그인 중인지 알 수 없게 한다.

        리프레시 토큰은 해시로만 계정에 남긴다. 액세스 토큰에는 그 해시를 넣어,
        다시 로그인하거나 로그아웃해 리프레시 토큰이 바뀌면 이전 액세스 토큰을 쓸 수 없게 한다.

        잠금(login_locks)은 비밀번호를 보기 전에 확인하고, 잠겨 있으면 그대로 거절한다.
        없는 아이디·틀린 비밀번호는 실패로 세고, 비밀번호가 맞으면 쌓인 실패를 지운다.
        사용 중지·중복 로그인으로 거절돼도 비밀번호는 맞았으므로 실패를 지운다.

        성공·실패·거절 모두 감사 기록을 남긴다. 성공은 리프레시 토큰 저장과 함께 저장된다.
        """
        lock = await self.login_lock_service.get_lock(request.email, client.ip_address)
        if lock is not None:
            account_id = await self.account_service.get_account_id_by_email(request.email)
            await self._record_login_problem(
                AuditAction.LOGIN_REJECTED,
                _REJECTED_REASONS[lock.scope],
                request,
                client,
                account_id,
            )
            raise _lock_error(lock)

        check = await self.account_service.verify_login(
            request.email, request.password, inactive_days=self.settings.account_inactive_days
        )
        if check.outcome in _FAILED_REASONS:
            await self._fail_login(
                AuditAction.LOGIN_FAILED,
                _FAILED_REASONS[check.outcome],
                LoginFailedError,
                request,
                client,
                check.account_id,
            )
        account = check.account
        if account is None:
            # 비밀번호는 맞았지만 사용 중지·미사용으로 막힌 계정이다.
            await self.login_lock_service.clear_failures(request.email)
            reason, error = _REJECTED_CHECKS[check.outcome]
            await self._record_login_problem(
                AuditAction.LOGIN_REJECTED, reason, request, client, check.account_id
            )
            raise error()
        totp_step = await self._verify_login_totp(account, request, client)
        # 비밀번호와 2차 인증 번호가 모두 맞았으므로 쌓인 실패를 지운다 (LG-02).
        # 비밀번호만 맞았을 때 지우면, 비밀번호를 아는 사람이 번호를 끝없이 넣어 볼 수 있다.
        await self.login_lock_service.clear_failures(request.email)
        if account.has_active_session and not request.is_force:
            await self._record_login_problem(
                AuditAction.LOGIN_REJECTED,
                AuditReason.DUPLICATE_SESSION,
                request,
                client,
                account.id,
            )
            raise DuplicateSessionError()

        tokens = self._issue_login_tokens(account.user_key)
        try:
            await self._save_login(account, totp_step, tokens, request, client)
        except _TotpReusedError:
            # 트랜잭션이 되돌려진 뒤에 남긴다. 안에서 남기면 함께 사라진다.
            await self._fail_login(
                AuditAction.TOTP_FAILED,
                AuditReason.TOTP_REUSED,
                TotpInvalidError,
                request,
                client,
                account.id,
            )

        return self._login_result(
            tokens,
            account.name,
            account.account_role,
            is_password_change_required=account.is_password_change_required,
            is_totp_setup_required=account.is_totp_setup_required,
        )

    async def _verify_login_totp(
        self, account: LoginAccount, request: LoginRequest, client: ClientInfo
    ) -> int | None:
        """2차 인증을 등록한 계정이면 번호를 확인하고 그 시간 구간을 돌려준다 (LG-03).

        - 등록하지 않은 계정은 None
        - 번호가 없으면 TotpRequiredError. 실패로 세지 않고 감사 기록도 남기지 않는다
        - 틀렸거나 이미 쓴 구간이면 로그인 실패로 세고 TotpInvalidError (잠금이 걸리면 잠금 오류)

        쓴 구간은 여기서 남기지 않고 로그인을 저장할 때 남긴다.
        중복 로그인으로 거절된 뒤 같은 번호로 다시 보낼 수 있게 한다.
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
        now = datetime.now(UTC)
        step = verify_totp_code(secret, request.totp_code, now, credential.last_used_step)
        if step is None:
            # 응답은 같고 감사 기록의 이유만 나눈다. 이미 쓴 구간의 맞는 번호면 재사용이다.
            is_reused = (
                credential.last_used_step is not None
                and verify_totp_code(secret, request.totp_code, now, None) is not None
            )
            await self._fail_login(
                AuditAction.TOTP_FAILED,
                AuditReason.TOTP_REUSED if is_reused else AuditReason.WRONG_TOTP_CODE,
                TotpInvalidError,
                request,
                client,
                account.id,
            )
        return step

    async def _save_login(
        self,
        account: LoginAccount,
        totp_step: int | None,
        tokens: _IssuedTokens,
        request: LoginRequest,
        client: ClientInfo,
    ) -> None:
        """리프레시 토큰·접속 기록과 감사 기록을 함께 저장한다.

        같은 번호로 동시에 들어온 로그인은 하나만 통과하고, 나머지는 _TotpReusedError 로 되돌린다.
        """
        async with in_transaction(DEFAULT_CONNECTION):
            if totp_step is not None and not await self.account_service.record_totp_use(
                account.id, totp_step
            ):
                raise _TotpReusedError()
            await self.account_service.record_login(
                account.id,
                refresh_token_hash=tokens.refresh_token_hash,
                refresh_token_expires_at=tokens.expires_at,
                visited_at=tokens.issued_at,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.LOGIN_SUCCEEDED,
                    actor=account_actor(account),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(account.id),
                    # is_force 로 이전 로그인을 끝내고 들어왔다.
                    reason=AuditReason.NEW_LOGIN if account.has_active_session else None,
                    login_email=request.email,
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )
            if totp_step is not None:
                await self.audit_service.record(
                    AuditEntry(
                        action=AuditAction.TOTP_VERIFIED,
                        actor=account_actor(account),
                        target_type=AuditTargetType.ACCOUNT,
                        target_id=str(account.id),
                        login_email=request.email,
                        ip_address=client.ip_address,
                        user_agent=client.user_agent,
                    )
                )

    async def refresh(self, refresh_token: str | None, client: ClientInfo) -> TokenRefreshResult:
        """쿠키의 리프레시 토큰으로 새 액세스·리프레시 토큰을 발급한다.

        유효 시간은 갱신용 설정값(refreshed_*_seconds)을 쓴다.

        확인은 _verify_refresh_token. 실패는 감사 기록을 남긴 뒤 오류를 낸다. 성공은 남기지 않는다.
        """
        account, _claims, current_hash = await self._verify_refresh_token(refresh_token, client)
        secret = self.settings.jwt_secret.get_secret_value()

        # 토큰의 만료 시각(exp)은 초 단위라, 응답에 주는 시각과 맞도록 초 아래를 버린다.
        refreshed_at = datetime.now(UTC).replace(microsecond=0)
        access_expires_at = refreshed_at + timedelta(
            seconds=self.settings.refreshed_access_token_seconds
        )
        refresh_expires_at = refreshed_at + timedelta(
            seconds=self.settings.refreshed_refresh_token_seconds
        )
        new_refresh_token = encode_refresh_token(
            user_key=account.user_key, expires_at=refresh_expires_at, secret=secret
        )
        new_hash = hash_token(new_refresh_token)
        access_token = encode_access_token(
            user_key=account.user_key,
            refresh_token_hash=new_hash,
            expires_at=access_expires_at,
            secret=secret,
        )

        is_replaced = await self.account_service.replace_refresh_token(
            account.id,
            current_hash=current_hash,
            new_hash=new_hash,
            new_expires_at=refresh_expires_at,
        )
        if not is_replaced:
            # 확인한 뒤 저장하기 전에 다른 요청(다른 탭의 갱신, 다른 곳의 로그인)이 먼저 바꿨다.
            await self._fail_refresh(AuditReason.SESSION_REPLACED, client, account.id)
            raise SessionReplacedError()

        response = TokenRefreshResponse(
            access_token=access_token,
            access_token_expires_at=access_expires_at,
            refresh_token_expires_at=refresh_expires_at,
        )
        return TokenRefreshResult(
            response=response,
            refresh_token=new_refresh_token,
            refresh_cookie_max_age=self.settings.refreshed_refresh_token_seconds,
        )

    async def restore(self, refresh_token: str | None, client: ClientInfo) -> TokenRefreshResponse:
        """새로고침한 화면에 쿠키의 리프레시 토큰으로 새 액세스 토큰을 준다 (2026-12-18 결정).

        로그인을 늘리지 않는다. 새 액세스 토큰은 지금 리프레시 토큰과 같은 시각에 끝나고,
        리프레시 토큰은 바꾸지 않는다.
        바꾸면 다른 탭의 액세스 토큰이 거절되어 그 탭이 갱신을 부른다.

        확인 순서·실패 응답·감사 기록은 refresh 와 같다. 성공은 남기지 않는다.
        """
        account, claims, current_hash = await self._verify_refresh_token(refresh_token, client)
        access_token = encode_access_token(
            user_key=account.user_key,
            refresh_token_hash=current_hash,
            expires_at=claims.expires_at,
            secret=self.settings.jwt_secret.get_secret_value(),
        )
        return TokenRefreshResponse(
            access_token=access_token,
            access_token_expires_at=claims.expires_at,
            refresh_token_expires_at=claims.expires_at,
        )

    async def _verify_refresh_token(
        self, refresh_token: str | None, client: ClientInfo
    ) -> tuple[SessionAccount, RefreshTokenClaims, str]:
        """리프레시 토큰 → 계정 → 저장된 해시 → 계정 상태 순서로 본다. 실패는 감사 기록 후 오류.

        맞는 토큰을 가진 사람에게만 계정 상태를 알린다. 돌려주는 값은 (계정, 토큰 내용, 토큰 해시).
        """
        if not refresh_token:
            await self._fail_refresh(AuditReason.SESSION_EXPIRED, client, None)
            raise SessionExpiredError()
        secret = self.settings.jwt_secret.get_secret_value()
        try:
            claims = decode_refresh_token(refresh_token, secret)
        except TokenExpiredError as error:
            await self._fail_refresh(AuditReason.SESSION_EXPIRED, client, None)
            raise SessionExpiredError() from error
        except InvalidTokenError as error:
            await self._fail_refresh(AuditReason.INVALID_SESSION, client, None)
            raise SessionTokenInvalidError() from error

        account = await self.account_service.get_session_account(
            claims.user_key, inactive_days=self.settings.account_inactive_days
        )
        if account is None:
            await self._fail_refresh(AuditReason.INVALID_SESSION, client, None)
            raise SessionTokenInvalidError()
        if not account.refresh_token_hash:
            # 로그아웃해서 비었다.
            await self._fail_refresh(AuditReason.SESSION_EXPIRED, client, account.id)
            raise SessionExpiredError()
        current_hash = hash_token(refresh_token)
        if account.refresh_token_hash != current_hash:
            await self._fail_refresh(AuditReason.SESSION_REPLACED, client, account.id)
            raise SessionReplacedError()
        if not account.is_active:
            await self._fail_refresh(AuditReason.ACCOUNT_STOPPED, client, account.id)
            raise RefreshAccountStoppedError()
        if account.is_inactive:
            await self._fail_refresh(AuditReason.ACCOUNT_INACTIVE, client, account.id)
            raise RefreshAccountInactiveError()
        return account, claims, current_hash

    async def authenticate(self, access_token: str | None, client: ClientInfo) -> CurrentAccount:
        """액세스 토큰으로 로그인한 계정을 찾고 마지막 접속 정보를 남긴다.

        토큰 → 계정 → 저장된 리프레시 토큰 해시 → 사용 여부 순서로 본다.
        끝난 로그인의 토큰으로는 계정 상태를 판단하지 않는다.
        어느 단계에서 실패해도 UnauthenticatedError 하나로 알린다.
        """
        if not access_token:
            raise UnauthenticatedError()
        secret = self.settings.jwt_secret.get_secret_value()
        try:
            claims = decode_access_token(access_token, secret)
        except (TokenExpiredError, InvalidTokenError) as error:
            raise UnauthenticatedError() from error

        # 로그인 뒤 요청은 미사용으로 막지 않는다. 요청마다 마지막 접속 시각이 바뀌어
        # 쓰고 있는 세션은 미사용 기간에 걸릴 수 없다 (is_inactive 는 보지 않는다).
        account = await self.account_service.get_session_account(
            claims.user_key, inactive_days=self.settings.account_inactive_days
        )
        if account is None:
            raise UnauthenticatedError()
        # 로그아웃해 비었거나, 다른 곳의 로그인·토큰 갱신으로 리프레시 토큰이 바뀌었다.
        # 토큰 안의 해시는 비어 있을 수 없어(lib/tokens.py), 비교 하나로 두 경우를 모두 막는다.
        if account.refresh_token_hash != claims.refresh_token_hash:
            raise UnauthenticatedError()
        if not account.is_active:
            raise UnauthenticatedError()

        await self.account_service.record_visit(
            account.id,
            visited_at=datetime.now(UTC),
            ip_address=client.ip_address,
            user_agent=client.user_agent,
        )
        return CurrentAccount(
            id=account.id,
            user_key=account.user_key,
            name=account.name,
            account_role=account.account_role,
            center_id=account.center_id,
            is_account_manager=account.is_account_manager,
            is_password_change_required=account.is_password_change_required,
            is_totp_registered=account.is_totp_registered,
            is_totp_setup_required=account.is_totp_setup_required,
        )

    def ensure_password_changed(self, account: CurrentAccount) -> None:
        """비밀번호를 바꿔야 하는 계정이면 PasswordChangeRequiredError.

        감사 기록은 남기지 않는다.
        """
        if account.is_password_change_required:
            raise PasswordChangeRequiredError()

    def ensure_totp_set_up(self, account: CurrentAccount) -> None:
        """2차 인증을 등록해야 하는 관리자면 TotpSetupRequiredError (LG-03).

        병원 담당자는 선택이라 막지 않는다. 감사 기록은 남기지 않는다.
        """
        if account.is_totp_setup_required:
            raise TotpSetupRequiredError()

    async def start_totp_setup(self, account: CurrentAccount) -> TotpSetupResponse:
        """새 2차 인증 비밀값과 OTP 앱 등록 주소를 준다. 아무것도 저장하지 않는다.

        사용자가 앱에 등록하고 번호를 입력하면 confirm_totp 로 비밀값과 번호를 함께 받는다.
        서버가 등록 중인 상태를 들고 있지 않게 한다. 이미 등록했으면 TotpAlreadyRegisteredError.
        """
        if account.is_totp_registered:
            raise TotpAlreadyRegisteredError()
        email = (await self.account_service.get_account(account.id)).email
        secret = generate_totp_secret()
        return TotpSetupResponse(
            secret=secret, otpauth_uri=build_totp_uri(secret, email, self.settings.totp_issuer)
        )

    async def confirm_totp(
        self, account: CurrentAccount, request: TotpConfirmRequest, client: ClientInfo
    ) -> None:
        """번호가 그 비밀값으로 만든 것이면 비밀값을 암호화해 저장한다 (LG-03, LG-04).

        번호가 맞아야 저장하므로, 사용자가 앱에 제대로 등록했는지 확인한 뒤에만 켜진다.
        - 이미 등록했으면 TotpAlreadyRegisteredError
        - 번호가 틀리면 TotpConfirmFailedError. 저장하지 않고 감사 기록도 남기지 않는다

        등록과 감사 기록은 함께 저장된다.
        """
        if account.is_totp_registered:
            raise TotpAlreadyRegisteredError()
        now = datetime.now(UTC)
        used_step = verify_totp_code(request.secret, request.code, now, None)
        if used_step is None:
            raise TotpConfirmFailedError()
        data = TotpRegistrationData(
            account_id=account.id,
            totp_secret_encrypted=encrypt_text(
                request.secret, self.settings.totp_encryption_key.get_secret_value()
            ),
            registered_at=now,
            used_step=used_step,
        )
        async with in_transaction(DEFAULT_CONNECTION):
            # 같은 계정의 등록이 동시에 오면 먼저 들어간 하나만 저장된다.
            if not await self.account_service.register_totp(data):
                raise TotpAlreadyRegisteredError()
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.TOTP_REGISTERED,
                    actor=account_actor(account),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(account.id),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )

    def ensure_admin(self, account: CurrentAccount) -> None:
        """관리자가 아니면 AdminRequiredError."""
        if account.account_role != AccountRole.ADMIN:
            raise AdminRequiredError()

    def ensure_account_manager(self, account: CurrentAccount) -> None:
        """계정 관리 권한이 없으면 AccountManagerRequiredError."""
        if not account.is_account_manager:
            raise AccountManagerRequiredError()

    async def logout(self, account: CurrentAccount, client: ClientInfo) -> None:
        """리프레시 토큰을 비워 로그인을 끝낸다. 갖고 있던 액세스 토큰도 바로 쓸 수 없다.

        감사 기록은 리프레시 토큰 비우기와 함께 저장된다.
        """
        async with in_transaction(DEFAULT_CONNECTION):
            await self.account_service.clear_refresh_token(account.id)
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.LOGOUT,
                    actor=account_actor(account),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(account.id),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )

    async def change_password(
        self, account: CurrentAccount, request: PasswordChangeRequest, client: ClientInfo
    ) -> LoginResult:
        """현재 비밀번호를 확인하고 새 비밀번호로 바꾼 뒤 새 토큰을 발급한다 (로그인 응답 모양).

        현재 → 최근 비밀번호 순서로 본다. 새 비밀번호의 작성 규칙은 요청 스키마가 먼저 본다.
        - 현재 비밀번호가 틀리면 CurrentPasswordMismatchError. 로그인 잠금에는 세지 않는다
        - 현재 또는 최근 비밀번호와 같으면 PasswordReusedError

        리프레시 토큰이 바뀌어 이전 액세스·리프레시 토큰은 더 쓸 수 없다.
        비밀번호, 이전 비밀번호 이력, 새 리프레시 토큰, 감사 기록은 함께 저장된다.
        실패도 감사 기록을 남긴 뒤 오류를 낸다.
        """
        history_count = self.settings.password_history_count
        check = await self.account_service.check_password_change(
            account.id,
            request.current_password,
            request.new_password,
            history_count=history_count,
        )
        if check.outcome is PasswordChangeOutcome.WRONG_CREDENTIAL:
            await self._record_password_change(
                AuditAction.CREDENTIAL_CHANGE_FAILED, AuditReason.WRONG_CREDENTIAL, account, client
            )
            raise CurrentPasswordMismatchError()
        if check.outcome is PasswordChangeOutcome.CREDENTIAL_REUSED:
            await self._record_password_change(
                AuditAction.CREDENTIAL_CHANGE_FAILED, AuditReason.CREDENTIAL_REUSED, account, client
            )
            raise PasswordReusedError()

        tokens = self._issue_login_tokens(account.user_key)
        async with in_transaction(DEFAULT_CONNECTION):
            await self.account_service.change_password(
                account.id,
                request.new_password,
                history_count=history_count,
                refresh_token_hash=tokens.refresh_token_hash,
                refresh_token_expires_at=tokens.expires_at,
            )
            await self._record_password_change(
                AuditAction.CREDENTIAL_CHANGED,
                AuditReason.REQUIRED_CHANGE if check.was_change_required else None,
                account,
                client,
            )
        # 바꿨으므로 비밀번호 변경 필요 여부는 거짓이다. 2차 인증 등록은 그다음 단계다.
        return self._login_result(
            tokens,
            account.name,
            account.account_role,
            is_password_change_required=False,
            is_totp_setup_required=account.is_totp_setup_required,
        )

    def _issue_login_tokens(self, user_key: str) -> _IssuedTokens:
        """로그인 유효 시간으로 액세스·리프레시 토큰을 만든다. 두 토큰은 같은 시각에 끝난다."""
        # 토큰의 만료 시각(exp)은 초 단위라, 응답에 주는 시각과 맞도록 초 아래를 버린다.
        issued_at = datetime.now(UTC).replace(microsecond=0)
        expires_at = issued_at + timedelta(seconds=self.settings.login_token_seconds)
        secret = self.settings.jwt_secret.get_secret_value()
        refresh_token = encode_refresh_token(
            user_key=user_key, expires_at=expires_at, secret=secret
        )
        refresh_token_hash = hash_token(refresh_token)
        access_token = encode_access_token(
            user_key=user_key,
            refresh_token_hash=refresh_token_hash,
            expires_at=expires_at,
            secret=secret,
        )
        return _IssuedTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            refresh_token_hash=refresh_token_hash,
            issued_at=issued_at,
            expires_at=expires_at,
        )

    def _login_result(
        self,
        tokens: _IssuedTokens,
        name: str,
        account_role: AccountRole,
        *,
        is_password_change_required: bool,
        is_totp_setup_required: bool,
    ) -> LoginResult:
        response = LoginResponse(
            access_token=tokens.access_token,
            access_token_expires_at=tokens.expires_at,
            refresh_token_expires_at=tokens.expires_at,
            name=name,
            account_role=account_role,
            is_password_change_required=is_password_change_required,
            is_totp_setup_required=is_totp_setup_required,
        )
        return LoginResult(
            response=response,
            refresh_token=tokens.refresh_token,
            refresh_cookie_max_age=self.settings.login_token_seconds,
        )

    async def _record_password_change(
        self,
        action: AuditAction,
        reason: AuditReason | None,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> None:
        """비밀번호 변경 성공·실패를 남긴다. 한 사람과 대상 모두 로그인한 본인이다."""
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=account_actor(account),
                target_type=AuditTargetType.ACCOUNT,
                target_id=str(account.id),
                reason=reason,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )

    async def _fail_login(
        self,
        action: AuditAction,
        reason: AuditReason,
        error: type[ApiError],
        request: LoginRequest,
        client: ClientInfo,
        account_id: int | None,
    ) -> NoReturn:
        """없는 아이디·틀린 비밀번호·틀린 2차 인증 번호를 실패로 세고 남긴 뒤 error 를 낸다.

        세 가지 모두 같은 실패 횟수와 잠금 기준을 쓴다 (LG-02).

        이번 실패로 잠금이 걸렸으면 그 잠금도 남기고, 이 요청부터 잠금 오류를 준다.
        """
        lock = await self.login_lock_service.record_failure(
            request.email, account_id, client.ip_address
        )
        await self._record_login_problem(action, reason, request, client, account_id)
        if lock is None:
            raise error()
        await self._record_login_problem(
            AuditAction.LOGIN_LOCKED,
            _LOCKED_REASONS[lock.scope],
            request,
            client,
            account_id,
            after_value={
                "locked_until": None
                if lock.locked_until is None
                else lock.locked_until.isoformat(timespec="seconds")
            },
        )
        raise _lock_error(lock)

    async def _record_login_problem(
        self,
        action: AuditAction,
        reason: AuditReason,
        request: LoginRequest,
        client: ClientInfo,
        account_id: int | None,
        *,
        after_value: dict[str, str | None] | None = None,
    ) -> None:
        """로그인 실패·거절·잠금을 남긴다. 계정 주인인지 알 수 없어 한 사람은 ANONYMOUS 다."""
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=ANONYMOUS_ACTOR,
                target_type=AuditTargetType.ACCOUNT,
                target_id=_target_id(account_id),
                reason=reason,
                after_value=after_value,
                login_email=request.email,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )

    async def _fail_refresh(
        self, reason: AuditReason, client: ClientInfo, account_id: int | None
    ) -> None:
        """토큰 갱신 실패를 남긴다. 토큰을 가진 사람이 계정 주인인지 알 수 없어 ANONYMOUS 다."""
        await self.audit_service.record(
            AuditEntry(
                action=AuditAction.REFRESH_FAILED,
                actor=ANONYMOUS_ACTOR,
                target_type=AuditTargetType.ACCOUNT,
                target_id=_target_id(account_id),
                reason=reason,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )


class _TotpReusedError(Exception):
    """로그인을 저장하는 트랜잭션 안에서 같은 번호가 먼저 쓰인 것을 알았다.

    트랜잭션을 되돌린 뒤 실패로 세려고 쓴다. 밖으로 나가지 않는다.
    """


@dataclass(frozen=True)
class _IssuedTokens:
    """로그인·비밀번호 변경 때 새로 만든 토큰. 리프레시 토큰은 해시로만 계정에 남긴다."""

    access_token: str
    refresh_token: str
    refresh_token_hash: str
    issued_at: datetime
    expires_at: datetime


# 로그인 확인 결과 → 남길 사건, 이유, 낼 오류.
# 없는 아이디와 틀린 비밀번호는 같은 오류로 알려 계정이 있는지 드러나지 않게 한다.
_FAILED_REASONS: dict[LoginCheckOutcome, AuditReason] = {
    LoginCheckOutcome.UNKNOWN_EMAIL: AuditReason.UNKNOWN_EMAIL,
    LoginCheckOutcome.WRONG_CREDENTIAL: AuditReason.WRONG_CREDENTIAL,
}

# 비밀번호는 맞았지만 받지 않는 확인 결과 → 남길 이유, 낼 오류. 비밀번호가 맞을 때만 알린다.
_REJECTED_CHECKS: dict[LoginCheckOutcome, tuple[AuditReason, type[ApiError]]] = {
    LoginCheckOutcome.STOPPED: (AuditReason.ACCOUNT_STOPPED, AccountStoppedError),
    LoginCheckOutcome.INACTIVE: (AuditReason.ACCOUNT_INACTIVE, AccountInactiveError),
}

# 잠금이 걸릴 때 남기는 이유: 걸린 범위
_LOCKED_REASONS: dict[LoginLockScope, AuditReason] = {
    LoginLockScope.EMAIL_AND_IP: AuditReason.EMAIL_AND_IP,
    LoginLockScope.EMAIL: AuditReason.EMAIL,
    LoginLockScope.CONSECUTIVE_FAILURES: AuditReason.CONSECUTIVE_FAILURES,
}

# 잠긴 동안 거절할 때 남기는 이유: 시간이 지나면 풀리는지, 관리자가 풀어야 하는지
_REJECTED_REASONS: dict[LoginLockScope, AuditReason] = {
    LoginLockScope.EMAIL_AND_IP: AuditReason.LOCKED,
    LoginLockScope.EMAIL: AuditReason.LOCKED,
    LoginLockScope.CONSECUTIVE_FAILURES: AuditReason.CONSECUTIVE_FAILURES,
}


def _lock_error(lock: LoginLockState) -> LoginLockedError | AccountLockedError:
    if lock.retry_after_minutes is None:
        return AccountLockedError()
    return LoginLockedError(lock.retry_after_minutes)


def _target_id(account_id: int | None) -> str | None:
    return str(account_id) if account_id is not None else None
