import asyncio
from datetime import UTC, datetime
from functools import cache

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.accounts.exceptions import (
    AccountCenterInvalidError,
    AccountEmailDuplicatedError,
    AccountNotFoundError,
    PasswordPolicyViolationError,
    PasswordReusedError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import (
    AccountCreateData,
    AccountCreateRequest,
    AccountDetailResponse,
    AccountResponse,
    PasswordUpdateData,
    TotpCredential,
    TotpRegistrationData,
)
from app.audit_logs.schemas import AuditEntry
from app.audit_logs.service import AuditLogService
from app.core.pagination import PageParams, to_page_response
from app.core.responses import PageResponse
from app.enums.accounts import AccountStatus, AccountType
from app.enums.audit_logs import AuditEvent, AuditReason
from app.lib.passwords import hash_password, is_valid_password, verify_password


@cache
def _dummy_password_hash() -> str:
    """없는 계정에도 같은 시간 동안 비밀번호를 확인하려고 쓰는 해시 (보안 준수 기준 LG-01).

    없는 계정에서 바로 실패하면 응답이 빨라져, 응답 시간으로 계정이 있는지 알 수 있다.
    """
    return hash_password("dummy-password-for-timing")


class AccountService:
    def __init__(self, repository: AccountRepository, audit_service: AuditLogService) -> None:
        self.repository = repository
        self.audit_service = audit_service

    async def create_account(
        self, request: AccountCreateRequest, *, actor_account_id: int | None
    ) -> AccountResponse:
        """계정을 만들고 첫 비밀번호를 비밀번호 이력에 남긴다 (PW-03).

        actor_account_id: 만든 관리자의 계정 번호. 서버 명령(첫 관리자)으로 만들면 None.
        """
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
                await self.audit_service.record(
                    AuditEntry(
                        event=AuditEvent.ACCOUNT_CREATED,
                        reason=AuditReason.SERVER_COMMAND if actor_account_id is None else None,
                        actor_account_id=actor_account_id,
                        target_account_id=account.id,
                    )
                )
        except IntegrityError as error:
            # 아이디 중복은 DB unique 제약으로 막는다.
            # 먼저 조회해서 확인하면 동시에 들어온 두 요청이 모두 통과할 수 있다.
            raise AccountEmailDuplicatedError() from error
        return AccountResponse.model_validate(account)

    async def get_account(self, account_id: int) -> AccountResponse:
        """없으면 AccountNotFoundError."""
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        return AccountResponse.model_validate(account)

    async def find_accounts_paged(
        self,
        params: PageParams,
        *,
        keyword: str | None = None,
        center_id: int | None = None,
        status: AccountStatus | None = None,
    ) -> PageResponse[AccountDetailResponse]:
        page = await self.repository.find_accounts_paged(
            params, keyword=keyword, center_id=center_id, status=status
        )
        return to_page_response(page, AccountDetailResponse)

    async def get_account_detail(self, account_id: int) -> AccountDetailResponse:
        """없으면 AccountNotFoundError."""
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        return AccountDetailResponse.model_validate(account)

    async def verify_credentials(self, email: str, password: str) -> AccountResponse | None:
        """아이디와 비밀번호가 맞으면 계정을, 아니면 None 을 돌려준다. 계정 상태는 보지 않는다.

        없는 계정과 틀린 비밀번호를 구분하지 않는다 (LG-01).
        """
        account = await self.repository.get_account_by_email(email.strip().lower())
        password_hash = (
            account.password_hash if account else await asyncio.to_thread(_dummy_password_hash)
        )
        is_matched = await asyncio.to_thread(verify_password, password, password_hash)
        if account is None or not is_matched:
            return None
        return AccountResponse.model_validate(account)

    async def get_account_id_by_email(self, email: str) -> int | None:
        """없으면 None. 로그인 실패 기록에 계정을 이어 붙일 때 쓴다."""
        account = await self.repository.get_account_by_email(email.strip().lower())
        return account.id if account else None

    async def lock_account(self, account_id: int) -> None:
        """트랜잭션 안에서 부른다. 끝날 때까지 같은 계정의 다른 잠금 요청은 기다린다."""
        account = await self.repository.get_account_for_update(account_id)
        if account is None:
            raise AccountNotFoundError()

    async def record_login(self, account_id: int, logged_in_at: datetime) -> None:
        await self.repository.update_last_login_at(account_id, logged_in_at)

    async def register_totp(self, data: TotpRegistrationData) -> bool:
        """2차 인증 비밀값을 넣는다. 이미 등록한 계정이면 넣지 않고 False.

        바꾸거나 지우는 것은 다른 관리자의 재설정으로만 한다 (LG-05).
        """
        return await self.repository.update_totp_registration(data)

    async def get_totp_credential(self, account_id: int) -> TotpCredential | None:
        """2차 인증을 등록하지 않았으면 None."""
        account = await self.repository.get_account(account_id)
        if account is None or account.totp_secret_encrypted is None:
            return None
        return TotpCredential(
            totp_secret_encrypted=account.totp_secret_encrypted,
            last_used_step=account.totp_last_used_step,
        )

    async def record_totp_use(self, account_id: int, step: int) -> bool:
        """쓴 번호의 시간 구간을 남긴다. 이미 그 구간이나 그 뒤의 번호를 썼으면 False (재사용)."""
        return await self.repository.update_totp_last_used_step(account_id, step)

    async def change_password(
        self, account_id: int, new_password: str, *, history_count: int, changed_at: datetime
    ) -> None:
        """새 비밀번호를 검사하고 바꾼다. 트랜잭션 안에서 부른다 (PW-02, PW-03).

        작성 규칙에 맞지 않으면 PasswordPolicyViolationError,
        최근 history_count 개(지금 비밀번호 포함)와
        같으면 PasswordReusedError. 현재 비밀번호 확인은 부르는 쪽이 먼저 한다.
        """
        if not is_valid_password(new_password):
            raise PasswordPolicyViolationError()
        recent_hashes = await self.repository.find_recent_password_hashes(account_id, history_count)
        for recent_hash in recent_hashes:
            if await asyncio.to_thread(verify_password, new_password, recent_hash):
                raise PasswordReusedError()
        password_hash = await asyncio.to_thread(hash_password, new_password)
        await self.repository.update_password(
            PasswordUpdateData(
                account_id=account_id, password_hash=password_hash, changed_at=changed_at
            )
        )
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        await self.repository.create_password_history(account, password_hash)
