from datetime import UTC, datetime, timedelta

from app.accounts.service import AccountService
from app.auth.exceptions import DuplicateSessionError
from app.auth.schemas import ClientInfo, LoginRequest, LoginResponse, LoginResult
from app.core.config import Settings
from app.lib.tokens import encode_access_token, encode_refresh_token, hash_token


class AuthService:
    def __init__(self, account_service: AccountService, settings: Settings) -> None:
        self.account_service = account_service
        self.settings = settings

    async def login(self, request: LoginRequest, client: ClientInfo) -> LoginResult:
        """아이디·비밀번호를 확인하고 토큰을 발급한다. 액세스·리프레시 토큰 모두 같은 시각에 끝난다.

        이미 로그인된 곳이 있으면 DuplicateSessionError.
        is_force 가 참이면 새 리프레시 토큰으로 바꿔 이전 로그인을 끝낸다.
        비밀번호와 사용 여부를 확인한 뒤에 보아, 틀린 비밀번호로는 로그인 중인지 알 수 없게 한다.

        리프레시 토큰은 해시로만 계정에 남긴다. 액세스 토큰에는 그 해시를 넣어,
        다시 로그인하거나 로그아웃해 리프레시 토큰이 바뀌면 이전 액세스 토큰을 쓸 수 없게 한다.
        """
        account = await self.account_service.verify_login(request.email, request.password)
        if account.has_active_session and not request.is_force:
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

        await self.account_service.record_login(
            account.id,
            refresh_token_hash=refresh_token_hash,
            refresh_token_expires_at=expires_at,
            visited_at=logged_in_at,
            ip_address=client.ip_address,
            user_agent=client.user_agent,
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
