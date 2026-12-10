from datetime import datetime

from fastapi_pagination import Page
from tortoise.expressions import Q

from app.accounts.schemas import AccountCreateData, PasswordUpdateData, TotpRegistrationData
from app.core.pagination import PageParams, paginate
from app.db.models import Account, PasswordHistory
from app.enums.accounts import AccountStatus


class AccountRepository:
    async def get_account(self, account_id: int) -> Account | None:
        return await Account.get_or_none(id=account_id)

    async def get_account_for_update(self, account_id: int) -> Account | None:
        """트랜잭션이 끝날 때까지 이 계정 행을 잠근다.

        같은 계정의 동시 요청을 차례로 처리하려고 쓴다.
        """
        return await Account.select_for_update().get_or_none(id=account_id)

    async def find_accounts_paged(
        self,
        params: PageParams,
        *,
        keyword: str | None = None,
        center_id: int | None = None,
        status: AccountStatus | None = None,
    ) -> Page[Account]:
        """최근에 만든 계정 순. keyword 는 이름이나 아이디에 들어간 단어."""
        query = Account.all().order_by("-id")
        if keyword is not None:
            query = query.filter(Q(name__icontains=keyword) | Q(email__icontains=keyword))
        if center_id is not None:
            query = query.filter(center_id=center_id)
        if status is not None:
            query = query.filter(status=status)
        return await paginate(query, params)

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

    async def update_totp_registration(self, data: TotpRegistrationData) -> bool:
        """2차 인증을 아직 등록하지 않은 계정에만 넣는다. 넣었으면 True.

        조건을 같은 UPDATE 에 걸어, 동시에 온 두 등록 중 하나만 들어가게 한다.
        """
        updated_count = await Account.filter(
            id=data.account_id, totp_registered_at__isnull=True
        ).update(
            totp_secret_encrypted=data.totp_secret_encrypted,
            totp_registered_at=data.registered_at,
            totp_last_used_step=data.used_step,
        )
        return updated_count > 0

    async def update_totp_last_used_step(self, account_id: int, step: int) -> bool:
        """마지막으로 쓴 시간 구간보다 뒤일 때만 바꾼다. 바꿨으면 True.

        조건을 같은 UPDATE 에 걸어, 같은 번호로 동시에 들어온 두 로그인 중 하나만 통과하게 한다.
        """
        updated_count = await Account.filter(
            Q(totp_last_used_step__isnull=True) | Q(totp_last_used_step__lt=step),
            id=account_id,
        ).update(totp_last_used_step=step)
        return updated_count > 0

    async def find_recent_password_hashes(self, account_id: int, limit: int) -> list[str]:
        """최근에 정한 비밀번호 해시부터 limit 개. 지금 비밀번호가 맨 앞이다."""
        histories = await PasswordHistory.filter(account_id=account_id).order_by("-id").limit(limit)
        return [history.password_hash for history in histories]

    async def update_password(self, data: PasswordUpdateData) -> None:
        """비밀번호를 바꾸고 강제 변경 표시를 끈다."""
        await Account.filter(id=data.account_id).update(
            password_hash=data.password_hash,
            password_changed_at=data.changed_at,
            password_change_required=False,
        )
