from app.accounts.schemas import AccountCreateData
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
