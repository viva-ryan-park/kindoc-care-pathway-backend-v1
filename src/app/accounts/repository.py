from datetime import datetime

from app.accounts.schemas import AccountCreateData, AccountLoginRecord
from app.db.models import Account


class AccountRepository:
    async def create_account(self, data: AccountCreateData) -> Account:
        return await Account.create(
            user_key=data.user_key,
            email=data.email,
            password_hash=data.password_hash,
            name=data.name,
            phone_number=data.phone_number,
            account_type=data.account_type,
            center_id=data.center_id,
            is_active=data.is_active,
        )

    async def get_account_by_email(self, email: str) -> Account | None:
        # DB 정렬 규칙이 대소문자를 구분하지 않아 대소문자만 다른 주소도 찾는다.
        return await Account.get_or_none(email=email)

    async def update_login(self, account_id: int, record: AccountLoginRecord) -> None:
        await Account.filter(id=account_id).update(
            refresh_token_hash=record.refresh_token_hash,
            refresh_token_expires_at=record.refresh_token_expires_at,
            last_visit_at=record.visited_at,
            last_visit_ip_address=record.ip_address,
            last_visit_user_agent=record.user_agent,
        )

    async def get_account_by_user_key(self, user_key: str) -> Account | None:
        return await Account.get_or_none(user_key=user_key)

    async def update_refresh_token(
        self,
        account_id: int,
        *,
        current_hash: str,
        new_hash: str,
        new_expires_at: datetime,
    ) -> bool:
        """저장된 해시가 current_hash 그대로일 때만 바꾼다. 바꿨으면 True.

        같은 토큰으로 동시에 들어온 두 갱신 요청 중 하나만 성공한다.
        """
        updated_count = await Account.filter(id=account_id, refresh_token_hash=current_hash).update(
            refresh_token_hash=new_hash, refresh_token_expires_at=new_expires_at
        )
        return updated_count == 1
