import asyncio
import uuid
from datetime import UTC, datetime

from tortoise.exceptions import IntegrityError

from app.accounts.exceptions import (
    AccountEmailDuplicatedError,
    AccountNotFoundError,
    AccountStoppedError,
    LoginFailedError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import (
    AccountCreateData,
    AccountCreateRequest,
    AccountLoginRecord,
    AccountResponse,
    LoginAccount,
    SessionAccount,
)
from app.db.models import Account
from app.lib.passwords import hash_password, verify_password


class AccountService:
    def __init__(self, repository: AccountRepository) -> None:
        self.repository = repository

    async def create_account(self, request: AccountCreateRequest) -> AccountResponse:
        """계정을 만든다. 이메일이 이미 있으면 AccountEmailDuplicatedError."""
        # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
        password_hash = await asyncio.to_thread(hash_password, request.password)
        data = AccountCreateData(
            # UUID4 가 겹칠 확률은 무시할 만큼 작다. 겹치면 DB 고유 제약이 막는다.
            user_key=str(uuid.uuid4()),
            email=request.email,
            password_hash=password_hash,
            name=request.name,
            phone_number=request.phone_number,
            account_type=request.account_type,
            center_id=request.center_id,
            is_active=True,
        )
        try:
            account = await self.repository.create_account(data)
        except IntegrityError as error:
            # 이메일 중복은 DB 고유 제약으로 막는다.
            # 먼저 조회해서 확인하면 동시에 들어온 두 요청이 모두 통과할 수 있다.
            raise AccountEmailDuplicatedError() from error
        return AccountResponse.model_validate(account)

    async def verify_login(self, email: str, password: str) -> LoginAccount:
        """이메일 → 비밀번호 → 사용 여부 순서로 확인한다.

        없는 이메일이나 틀린 비밀번호는 LoginFailedError, 사용 안 함 계정은 AccountStoppedError.
        사용 여부를 비밀번호 뒤에 보아, 틀린 비밀번호로는 계정 상태를 알 수 없게 한다.
        """
        account = await self.repository.get_account_by_email(email)
        if account is None:
            raise LoginFailedError()
        # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
        if not await asyncio.to_thread(verify_password, password, account.password_hash):
            raise LoginFailedError()
        if not account.is_active:
            raise AccountStoppedError()
        return LoginAccount(
            id=account.id,
            user_key=account.user_key,
            name=account.name,
            account_type=account.account_type,
            has_active_session=_has_active_session(account),
        )

    async def record_login(
        self,
        account_id: int,
        *,
        refresh_token_hash: str,
        refresh_token_expires_at: datetime,
        visited_at: datetime,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        """로그인에 성공한 계정에 리프레시 토큰 해시와 마지막 접속 정보를 남긴다."""
        record = AccountLoginRecord(
            refresh_token_hash=refresh_token_hash,
            refresh_token_expires_at=refresh_token_expires_at,
            visited_at=visited_at,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        await self.repository.update_login(account_id, record)

    async def get_session_account(self, user_key: str) -> SessionAccount | None:
        """리프레시 토큰의 계정. 없으면 None."""
        account = await self.repository.get_account_by_user_key(user_key)
        return SessionAccount.model_validate(account) if account else None

    def ensure_active(self, account: SessionAccount) -> None:
        """사용이 중지된 계정이면 AccountStoppedError."""
        if not account.is_active:
            raise AccountStoppedError()

    async def replace_refresh_token(
        self,
        account_id: int,
        *,
        current_hash: str,
        new_hash: str,
        new_expires_at: datetime,
    ) -> bool:
        """저장된 해시가 current_hash 그대로일 때만 새 해시로 바꾼다. 바꿨으면 True."""
        return await self.repository.update_refresh_token(
            account_id, current_hash=current_hash, new_hash=new_hash, new_expires_at=new_expires_at
        )

    async def record_visit(
        self,
        account_id: int,
        *,
        visited_at: datetime,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        """로그인한 계정이 API 를 부를 때마다 마지막 접속 정보를 남긴다."""
        await self.repository.update_last_visit(
            account_id, visited_at=visited_at, ip_address=ip_address, user_agent=user_agent
        )

    async def clear_refresh_token(self, account_id: int) -> None:
        """리프레시 토큰 해시와 만료 시각을 비운다. 그 로그인의 토큰을 더 쓸 수 없다."""
        await self.repository.clear_refresh_token(account_id)

    async def get_account(self, account_id: int) -> AccountResponse:
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        return AccountResponse.model_validate(account)


def _has_active_session(account: Account) -> bool:
    """리프레시 토큰 해시가 있고 그 토큰이 아직 끝나지 않았으면 로그인된 곳이 있다."""
    expires_at = account.refresh_token_expires_at
    return (
        bool(account.refresh_token_hash)
        and expires_at is not None
        and expires_at > datetime.now(UTC)
    )
