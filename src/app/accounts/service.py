import asyncio
from datetime import UTC, datetime

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.accounts.exceptions import (
    AccountCenterInvalidError,
    AccountEmailDuplicatedError,
    PasswordPolicyViolationError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateData, AccountCreateRequest, AccountResponse
from app.enums.accounts import AccountType
from app.lib.passwords import hash_password, is_valid_password


class AccountService:
    def __init__(self, repository: AccountRepository) -> None:
        self.repository = repository

    async def create_account(self, request: AccountCreateRequest) -> AccountResponse:
        """계정을 만들고 첫 비밀번호를 비밀번호 이력에 남긴다 (PW-03)."""
        has_center = request.center_id is not None
        if has_center != (request.account_type == AccountType.USER):
            raise AccountCenterInvalidError()
        if not is_valid_password(request.password):
            raise PasswordPolicyViolationError()

        # bcrypt 는 CPU 를 오래 쓰는 동기 함수라 이벤트 루프를 막지 않게 스레드에서 돌린다.
        password_hash = await asyncio.to_thread(hash_password, request.password)
        data = AccountCreateData(
            email=request.email,
            name=request.name,
            account_type=request.account_type,
            center_id=request.center_id,
            password_hash=password_hash,
            password_change_required=request.password_change_required,
            password_changed_at=datetime.now(UTC),
        )
        try:
            async with in_transaction():
                account = await self.repository.create_account(data)
                await self.repository.create_password_history(account, password_hash)
        except IntegrityError as error:
            # 아이디 중복은 DB unique 제약으로 막는다.
            # 먼저 조회해서 확인하면 동시에 들어온 두 요청이 모두 통과할 수 있다.
            raise AccountEmailDuplicatedError() from error
        return AccountResponse.model_validate(account)
