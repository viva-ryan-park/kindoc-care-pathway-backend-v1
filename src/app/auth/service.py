from datetime import UTC, datetime, timedelta
from typing import NoReturn

from tortoise.transactions import in_transaction

from app.accounts.schemas import LoginCheckOutcome
from app.accounts.service import AccountService
from app.audit_logs.schemas import ANONYMOUS_ACTOR, AuditActor, AuditEntry
from app.audit_logs.service import AuditLogService
from app.auth.exceptions import (
    AccountStoppedError,
    AdminRequiredError,
    DuplicateSessionError,
    LoginFailedError,
    RefreshAccountStoppedError,
    SessionExpiredError,
    SessionReplacedError,
    SessionTokenInvalidError,
    UnauthenticatedError,
)
from app.auth.schemas import (
    ClientInfo,
    CurrentAccount,
    LoginRequest,
    LoginResponse,
    LoginResult,
    TokenRefreshResponse,
    TokenRefreshResult,
)
from app.core.config import Settings
from app.core.exceptions import ApiError
from app.enums.accounts import AccountType
from app.enums.audit_logs import AuditAction, AuditActorType, AuditReason, AuditTargetType
from app.lib.tokens import (
    InvalidTokenError,
    TokenExpiredError,
    decode_access_token,
    decode_refresh_token,
    encode_access_token,
    encode_refresh_token,
    hash_token,
)


class AuthService:
    def __init__(
        self, account_service: AccountService, audit_service: AuditLogService, settings: Settings
    ) -> None:
        self.account_service = account_service
        self.audit_service = audit_service
        self.settings = settings

    async def login(self, request: LoginRequest, client: ClientInfo) -> LoginResult:
        """아이디·비밀번호를 확인하고 토큰을 발급한다. 액세스·리프레시 토큰 모두 같은 시각에 끝난다.

        이미 로그인된 곳이 있으면 DuplicateSessionError.
        is_force 가 참이면 새 리프레시 토큰으로 바꿔 이전 로그인을 끝낸다.
        비밀번호와 사용 여부를 확인한 뒤에 보아, 틀린 비밀번호로는 로그인 중인지 알 수 없게 한다.

        리프레시 토큰은 해시로만 계정에 남긴다. 액세스 토큰에는 그 해시를 넣어,
        다시 로그인하거나 로그아웃해 리프레시 토큰이 바뀌면 이전 액세스 토큰을 쓸 수 없게 한다.

        성공·실패·거절 모두 감사 기록을 남긴다. 성공은 리프레시 토큰 저장과 함께 저장된다.
        """
        check = await self.account_service.verify_login(request.email, request.password)
        account = check.account
        if account is None:
            await self._reject_login(check.outcome, request, client, check.account_id)
        if account.has_active_session and not request.is_force:
            await self._record_login_problem(
                AuditAction.LOGIN_REJECTED,
                AuditReason.DUPLICATE_SESSION,
                request,
                client,
                account.id,
            )
            raise DuplicateSessionError()

        # 토큰의 만료 시각(exp)은 초 단위라, 응답에 주는 시각과 맞도록 초 아래를 버린다.
        logged_in_at = datetime.now(UTC).replace(microsecond=0)
        expires_at = logged_in_at + timedelta(seconds=self.settings.login_token_seconds)
        secret = self.settings.jwt_secret.get_secret_value()
        refresh_token = encode_refresh_token(
            user_key=account.user_key, expires_at=expires_at, secret=secret
        )
        refresh_token_hash = hash_token(refresh_token)
        access_token = encode_access_token(
            user_key=account.user_key,
            refresh_token_hash=refresh_token_hash,
            expires_at=expires_at,
            secret=secret,
        )

        async with in_transaction():
            await self.account_service.record_login(
                account.id,
                refresh_token_hash=refresh_token_hash,
                refresh_token_expires_at=expires_at,
                visited_at=logged_in_at,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.LOGIN_SUCCEEDED,
                    actor=_account_actor(
                        account.id, account.name, account.account_type, account.center_id
                    ),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(account.id),
                    # is_force 로 이전 로그인을 끝내고 들어왔다.
                    reason=AuditReason.NEW_LOGIN if account.has_active_session else None,
                    login_email=request.email,
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )

        response = LoginResponse(
            access_token=access_token,
            access_token_expires_at=expires_at,
            refresh_token_expires_at=expires_at,
            name=account.name,
            account_type=account.account_type,
        )
        return LoginResult(
            response=response,
            refresh_token=refresh_token,
            refresh_cookie_max_age=self.settings.login_token_seconds,
        )

    async def refresh(self, refresh_token: str | None, client: ClientInfo) -> TokenRefreshResult:
        """쿠키의 리프레시 토큰으로 새 액세스·리프레시 토큰을 발급한다.

        유효 시간은 갱신용 설정값(refreshed_*_seconds)을 쓴다.

        리프레시 토큰을 먼저 확인하고 그다음 사용 여부를 본다.
        맞는 토큰을 가진 사람에게만 계정 상태를 알린다.

        실패는 감사 기록을 남긴 뒤 오류를 낸다. 성공은 남기지 않는다.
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

        account = await self.account_service.get_session_account(claims.user_key)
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

        account = await self.account_service.get_session_account(claims.user_key)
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
            account_type=account.account_type,
            center_id=account.center_id,
        )

    def ensure_admin(self, account: CurrentAccount) -> None:
        """관리자가 아니면 AdminRequiredError."""
        if account.account_type != AccountType.ADMIN:
            raise AdminRequiredError()

    async def logout(self, account: CurrentAccount, client: ClientInfo) -> None:
        """리프레시 토큰을 비워 로그인을 끝낸다. 갖고 있던 액세스 토큰도 바로 쓸 수 없다.

        감사 기록은 리프레시 토큰 비우기와 함께 저장된다.
        """
        async with in_transaction():
            await self.account_service.clear_refresh_token(account.id)
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.LOGOUT,
                    actor=_account_actor(
                        account.id, account.name, account.account_type, account.center_id
                    ),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(account.id),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )

    async def _reject_login(
        self,
        outcome: LoginCheckOutcome,
        request: LoginRequest,
        client: ClientInfo,
        account_id: int | None,
    ) -> NoReturn:
        """확인을 통과하지 못한 로그인을 남기고 오류를 낸다."""
        action, reason, error = _LOGIN_PROBLEMS[outcome]
        await self._record_login_problem(action, reason, request, client, account_id)
        raise error()

    async def _record_login_problem(
        self,
        action: AuditAction,
        reason: AuditReason,
        request: LoginRequest,
        client: ClientInfo,
        account_id: int | None,
    ) -> None:
        """로그인 실패·거절을 남긴다. 계정 주인인지 알 수 없어 한 사람은 ANONYMOUS 다."""
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=ANONYMOUS_ACTOR,
                target_type=AuditTargetType.ACCOUNT,
                target_id=_target_id(account_id),
                reason=reason,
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


# 로그인 확인 결과 → 남길 사건, 이유, 낼 오류.
# 없는 아이디와 틀린 비밀번호는 같은 오류로 알려 계정이 있는지 드러나지 않게 한다.
_LOGIN_PROBLEMS: dict[LoginCheckOutcome, tuple[AuditAction, AuditReason, type[ApiError]]] = {
    LoginCheckOutcome.UNKNOWN_EMAIL: (
        AuditAction.LOGIN_FAILED,
        AuditReason.UNKNOWN_EMAIL,
        LoginFailedError,
    ),
    LoginCheckOutcome.WRONG_CREDENTIAL: (
        AuditAction.LOGIN_FAILED,
        AuditReason.WRONG_CREDENTIAL,
        LoginFailedError,
    ),
    LoginCheckOutcome.STOPPED: (
        AuditAction.LOGIN_REJECTED,
        AuditReason.ACCOUNT_STOPPED,
        AccountStoppedError,
    ),
}


def _account_actor(
    account_id: int, name: str, account_type: AccountType, center_id: int | None
) -> AuditActor:
    """본인 확인이 끝난 계정이 한 사람일 때."""
    actor_type = AuditActorType.ADMIN if account_type == AccountType.ADMIN else AuditActorType.USER
    return AuditActor(account_id=account_id, name=name, actor_type=actor_type, center_id=center_id)


def _target_id(account_id: int | None) -> str | None:
    return str(account_id) if account_id is not None else None
