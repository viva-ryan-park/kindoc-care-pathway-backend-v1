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
