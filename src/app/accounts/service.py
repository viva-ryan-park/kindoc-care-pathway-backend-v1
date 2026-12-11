import asyncio
import uuid

from tortoise.exceptions import IntegrityError

from app.accounts.exceptions import AccountEmailDuplicatedError
from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateData, AccountCreateRequest, AccountResponse
from app.lib.passwords import hash_password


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
