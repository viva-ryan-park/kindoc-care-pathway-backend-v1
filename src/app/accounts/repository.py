from datetime import datetime

from app.accounts.schemas import AccountCreateData
from app.db.models import Account, PasswordHistory


class AccountRepository:
    async def get_account(self, account_id: int) -> Account | None:
        return await Account.get_or_none(id=account_id)

    async def get_account_for_update(self, account_id: int) -> Account | None:
        """트랜잭션이 끝날 때까지 이 계정 행을 잠근다.

        같은 계정의 동시 요청을 차례로 처리하려고 쓴다.
        """
        return await Account.select_for_update().get_or_none(id=account_id)

    async def get_account_by_email(self, email: str) -> Account | None:
        return await Account.get_or_none(email=email)

    async def create_account(self, data: AccountCreateData) -> Account:
        return await Account.create(
            email=data.email,
            name=data.name,
            account_type=data.account_type,
            center_id=data.center_id,
            password_hash=data.password_hash,
            password_change_required=data.password_change_required,
            password_changed_at=data.password_changed_at,
        )

    async def create_password_history(self, account: Account, password_hash: str) -> None:
        await PasswordHistory.create(account=account, password_hash=password_hash)

    async def update_last_login_at(self, account_id: int, logged_in_at: datetime) -> None:
        await Account.filter(id=account_id).update(last_login_at=logged_in_at)
