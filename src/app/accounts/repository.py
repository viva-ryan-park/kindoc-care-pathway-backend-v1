from datetime import UTC, datetime
from typing import Any

from fastapi_pagination import Page
from tortoise.expressions import Q

from app.accounts.schemas import (
    AccountCreateData,
    AccountLoginBlockFilter,
    AccountLoginRecord,
    PasswordUpdateData,
    TotpRegistrationData,
)
from app.core.pagination import PageQuery, paginate
from app.db.models import Account, PasswordHistory
from app.enums.accounts import AccessService, AccountRole


class AccountRepository:
    async def create_account(self, data: AccountCreateData) -> Account:
        account = await Account.create(
            user_key=data.user_key,
            email=data.email,
            password_hash=data.password_hash,
            name=data.name,
            phone_number=data.phone_number,
            account_role=data.account_role,
            access_service=data.access_service,
            center_id=data.center_id,
            is_active=data.is_active,
            is_account_manager=data.is_account_manager,
            is_password_change_required=data.is_password_change_required,
        )
        # 응답에 소속 센터가 들어가므로 함께 가져온다.
        await account.fetch_related("center")
        return account

    async def find_accounts_paged(
        self,
        page_query: PageQuery,
        *,
        search: str | None = None,
        center_id: int | None = None,
        account_role: AccountRole | None = None,
        access_service: AccessService | None = None,
        is_active: bool | None = None,
        is_account_manager: bool | None = None,
        login_block: AccountLoginBlockFilter | None = None,
    ) -> Page[Account]:
        # 만든 순서. 응답에 소속 센터가 들어가므로 함께 가져온다.
        queryset = Account.all().select_related("center").order_by("id")
        if search is not None:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(center__name_kor__icontains=search)
            )
        if center_id is not None:
            queryset = queryset.filter(center_id=center_id)
        if account_role is not None:
            queryset = queryset.filter(account_role=account_role)
        if access_service is not None:
            queryset = queryset.filter(access_service=access_service)
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)
        if is_account_manager is not None:
            queryset = queryset.filter(is_account_manager=is_account_manager)
        if login_block is not None:
            blocked = _login_blocked(login_block)
            queryset = queryset.filter(blocked if login_block.is_blocked else ~blocked)
        return await paginate(queryset, page_query)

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
            # 초 아래까지 넣어, 같은 초에 다시 로그인해도 이전 로그인과 구분한다.
            logged_in_at=datetime.now(UTC),
        )

    async def update_totp_registration(self, data: TotpRegistrationData) -> bool:
        """2차 인증을 아직 등록하지 않은 계정에만 넣는다. 넣었으면 True.

        조건을 같은 UPDATE 에 걸어, 동시에 온 두 등록 가운데 하나만 들어가게 한다.
        """
        updated_count = await Account.filter(
            id=data.account_id, totp_registered_at__isnull=True
        ).update(
            totp_secret_encrypted=data.totp_secret_encrypted,
            totp_registered_at=data.registered_at,
            totp_last_used_step=data.used_step,
        )
        return updated_count > 0

    async def delete_totp_registration(self, account_id: int) -> bool:
        """2차 인증 비밀값을 지우고 리프레시 토큰을 비워 로그인을 끝낸다. 지웠으면 True.

        등록한 계정에만 걸어, 동시에 온 두 재설정 가운데 하나만 True 가 된다.
        """
        # 쿼리 update 는 updated_at 을 자동으로 바꾸지 않는다. 사람이 한 계정 변경이라 바꾼다.
        updated_count = await Account.filter(
            id=account_id, totp_registered_at__isnull=False
        ).update(
            updated_at=datetime.now(UTC),
            totp_secret_encrypted=None,
            totp_registered_at=None,
            totp_last_used_step=None,
            refresh_token_hash="",
            refresh_token_expires_at=None,
        )
        return updated_count > 0

    async def update_totp_last_used_step(self, account_id: int, step: int) -> bool:
        """마지막으로 쓴 시간 구간보다 뒤일 때만 바꾼다. 바꿨으면 True.

        조건을 같은 UPDATE 에 걸어, 같은 번호로 동시에 들어온 두 로그인 가운데 하나만 통과하게 한다.
        """
        updated_count = await Account.filter(
            Q(totp_last_used_step__isnull=True) | Q(totp_last_used_step__lt=step),
            id=account_id,
            totp_registered_at__isnull=False,
        ).update(totp_last_used_step=step)
        return updated_count > 0

    async def get_account(self, account_id: int) -> Account | None:
        # 응답에 소속 센터가 들어가므로 함께 가져온다.
        return await Account.get_or_none(id=account_id).select_related("center")

    async def update_account(self, account: Account, changes: dict[str, Any]) -> None:
        """changes: 바꿀 DB 칸 이름과 새 값.

        그 칸만 저장한다. 리프레시 토큰 같은 다른 칸을 읽어 둔 값으로 덮지 않는다.
        """
        await account.update_from_dict(changes).save(update_fields=[*changes, "updated_at"])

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

    async def update_last_visit(
        self,
        account_id: int,
        *,
        visited_at: datetime,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        # 쿼리 update 는 지정한 칸만 쓴다. updated_at(계정 정보를 고친 시각)은 바뀌지 않는다.
        await Account.filter(id=account_id).update(
            last_visit_at=visited_at,
            last_visit_ip_address=ip_address,
            last_visit_user_agent=user_agent,
        )

    async def clear_refresh_token(self, account_id: int) -> None:
        await Account.filter(id=account_id).update(
            refresh_token_hash="", refresh_token_expires_at=None
        )

    async def update_password(self, account_id: int, data: PasswordUpdateData) -> None:
        # 쿼리 update 는 updated_at 을 자동으로 바꾸지 않는다.
        # 비밀번호 변경은 사람이 한 계정 변경이라 updated_at 도 바꾼다
        # (토큰 저장·접속 기록처럼 저절로 쓰이는 값은 바꾸지 않는다).
        await Account.filter(id=account_id).update(
            updated_at=datetime.now(UTC),
            password_hash=data.password_hash,
            is_password_change_required=False,
            refresh_token_hash=data.refresh_token_hash,
            refresh_token_expires_at=data.refresh_token_expires_at,
        )

    async def update_inactivity_released_at(self, account_id: int, released_at: datetime) -> None:
        # 계정 정보를 고친 것이 아니라 updated_at 은 바꾸지 않는다.
        # (쿼리 update 는 updated_at 을 자동으로 바꾸지 않는다.)
        await Account.filter(id=account_id).update(inactivity_released_at=released_at)

    async def reset_password(
        self, account_id: int, password_hash: str, *, is_password_change_required: bool
    ) -> None:
        """다른 사람이 정한 비밀번호를 넣는다 (관리자 초기화, 서버 명령).

        리프레시 토큰을 비워 로그인을 끝낸다.
        """
        # 쿼리 update 는 updated_at 을 자동으로 바꾸지 않는다. 사람이 한 계정 변경이라 바꾼다.
        await Account.filter(id=account_id).update(
            updated_at=datetime.now(UTC),
            password_hash=password_hash,
            is_password_change_required=is_password_change_required,
            refresh_token_hash="",
            refresh_token_expires_at=None,
        )

    async def find_password_history_hashes(self, account_id: int, *, limit: int) -> list[str]:
        """최근에 넣은 것부터 limit 개의 이전 비밀번호 해시."""
        if limit < 1:
            return []
        hashes = (
            await PasswordHistory.filter(account_id=account_id)
            .order_by("-id")
            .limit(limit)
            .values_list("password_hash", flat=True)
        )
        return [str(password_hash) for password_hash in hashes]

    async def create_password_history(self, account_id: int, password_hash: str) -> None:
        await PasswordHistory.create(account_id=account_id, password_hash=password_hash)

    async def delete_old_password_histories(self, account_id: int, *, keep_count: int) -> None:
        """최근에 넣은 keep_count 개만 남기고 그 계정의 이전 비밀번호 해시를 지운다."""
        histories = PasswordHistory.filter(account_id=account_id)
        if keep_count < 1:
            await histories.delete()
            return
        keep_ids = await histories.order_by("-id").limit(keep_count).values_list("id", flat=True)
        await PasswordHistory.filter(account_id=account_id).exclude(id__in=keep_ids).delete()


def _login_blocked(login_block: AccountLoginBlockFilter) -> Q:
    """실패 잠금이 걸렸거나 미사용으로 막힌 계정 조건.

    미사용은 service 의 _is_inactive 와 같은 규칙이다: 마지막 접속·만든 시각·차단을 푼 시각 가운데
    비어 있지 않은 것이 모두 inactive_before 보다 앞서면 막힌다.
    이메일은 DB 비교가 대소문자를 가리지 않아 소문자 목록과 그대로 맞춘다.
    """
    cutoff = login_block.inactive_before
    inactive = (
        Q(created_at__lt=cutoff)
        & (Q(last_visit_at__isnull=True) | Q(last_visit_at__lt=cutoff))
        & (Q(inactivity_released_at__isnull=True) | Q(inactivity_released_at__lt=cutoff))
    )
    return Q(email__in=login_block.locked_emails) | inactive
