import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.accounts.exceptions import (
    AccountEmailDuplicatedError,
    AccountNotFoundError,
    AccountNotManagerError,
    AccountPasswordReusedError,
    OwnAccountChangeNotAllowedError,
)
from app.accounts.repository import AccountRepository
from app.accounts.schemas import (
    AccountCenter,
    AccountCreateData,
    AccountCreateRequest,
    AccountDetailResponse,
    AccountListItem,
    AccountListQuery,
    AccountLoginBlockFilter,
    AccountLoginRecord,
    AccountPasswordResetRequest,
    AccountResponse,
    AccountStatusUpdateRequest,
    AccountUpdateRequest,
    LoginAccount,
    LoginCheck,
    LoginCheckOutcome,
    PasswordChangeCheck,
    PasswordChangeOutcome,
    PasswordUpdateData,
    SessionAccount,
    TotpCredential,
    TotpRegistrationData,
)
from app.audit_logs.schemas import SYSTEM_ACTOR, AuditActor, AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings
from app.core.pagination import to_page_response
from app.core.responses import PageResponse
from app.db.config import DEFAULT_CONNECTION
from app.db.models import Account
from app.enums.accounts import AccessService, AccountRole
from app.enums.audit_logs import AuditAction, AuditReason, AuditTargetType
from app.lib.passwords import hash_password, verify_password
from app.login_locks.service import LoginLockService


class AccountService:
    def __init__(
        self,
        repository: AccountRepository,
        audit_service: AuditLogService,
        center_service: CheckupCenterService,
        login_lock_service: LoginLockService,
        settings: Settings,
    ) -> None:
        self.repository = repository
        self.audit_service = audit_service
        self.center_service = center_service
        self.login_lock_service = login_lock_service
        self.settings = settings

    async def create_managed_account(
        self, request: AccountCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> AccountDetailResponse:
        """계정 관리자가 화면에서 계정을 만든다. 처음 로그인할 때 비밀번호를 바꾸게 한다.

        관리자가 정한 비밀번호를 계속 쓰지 않게 하려는 것이다.
        """
        return await self.create_account(
            request, account_actor(account), client=client, is_password_change_required=True
        )

    async def create_account(
        self,
        request: AccountCreateRequest,
        actor: AuditActor,
        *,
        reason: str | None = None,
        client: ClientInfo | None = None,
        is_password_change_required: bool,
    ) -> AccountDetailResponse:
        """계정을 만들고 감사 기록을 남긴다. 계정과 기록은 함께 저장된다.

        actor 는 만든 사람이다 (서버 명령이면 SYSTEM_ACTOR, client 없음).
        is_password_change_required 는 기본값을 두지 않는다. 만드는 곳마다 정한다.

        - 없는 병원코드: CenterCodeNotFoundError (404)
        - 운영하지 않는 센터: CenterNotOperatingError (422)
        - 이미 있는 이메일: AccountEmailDuplicatedError (409)
        """
        center_id = await self._center_id(request.center_code)
        if center_id is not None:
            await self.center_service.ensure_center_operating(center_id)
        # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
        password_hash = await asyncio.to_thread(hash_password, request.password)
        data = AccountCreateData(
            # UUID4 가 겹칠 확률은 무시할 만큼 작다. 겹치면 DB 고유 제약이 막는다.
            user_key=str(uuid.uuid4()),
            email=request.email,
            password_hash=password_hash,
            name=request.name,
            phone_number=request.phone_number,
            account_role=request.account_role,
            # 접속 서비스는 지금 하나뿐이라 요청에서 받지 않고 서버가 넣는다.
            access_service=AccessService.PATHWAY,
            center_id=center_id,
            is_active=request.is_active,
            is_account_manager=request.is_account_manager,
            is_password_change_required=is_password_change_required,
        )
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                account = await self.repository.create_account(data)
                await self.audit_service.record(
                    AuditEntry(
                        action=AuditAction.ACCOUNT_CREATED,
                        actor=actor,
                        target_type=AuditTargetType.ACCOUNT,
                        target_id=str(account.id),
                        reason=reason,
                        after_value=_created_values(data),
                        ip_address=client.ip_address if client else None,
                        user_agent=client.user_agent if client else None,
                    )
                )
        except IntegrityError as error:
            # 이메일 중복은 DB 고유 제약으로 막는다.
            # 먼저 조회해서 확인하면 동시에 들어온 두 요청이 모두 통과할 수 있다.
            raise AccountEmailDuplicatedError() from error
        # 잠금은 이메일로 걸리므로, 없는 아이디로 실패가 쌓였던 이메일이면 새 계정도 잠겨 있다.
        return await self._to_detail(account)

    async def update_account(
        self,
        account_id: int,
        request: AccountUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> AccountDetailResponse:
        """계정 관리자가 계정을 고친다. 모든 칸을 받아 바뀐 칸만 저장한다.

        - 없는 병원코드: CenterCodeNotFoundError (404)
        """
        values = request.model_dump(by_alias=False, exclude={"center_code"})
        values["center_id"] = await self._center_id(request.center_code)
        return await self._update_account(account_id, values, account, client)

    async def _center_id(self, center_code: str | None) -> int | None:
        """요청의 병원코드를 저장할 센터 번호로 바꾼다. 코드가 없으면 None."""
        if center_code is None:
            return None
        return await self.center_service.get_center_id_by_code(center_code)

    async def update_account_status(
        self,
        account_id: int,
        request: AccountStatusUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> AccountDetailResponse:
        """계정 관리자가 사용 여부만 바꾼다 (목록의 토글). 규칙은 고치기와 같다."""
        return await self._update_account(
            account_id, {"is_active": request.is_active}, account, client
        )

    async def _update_account(
        self,
        account_id: int,
        values: dict[str, Any],
        account: CurrentAccount,
        client: ClientInfo,
    ) -> AccountDetailResponse:
        """values 가운데 지금 값과 다른 칸만 저장하고 감사 기록에 이전·새 값을 남긴다.

        바뀐 칸이 없으면 저장도 기록도 하지 않는다. 사용을 끄면 그 계정의 로그인을 바로 끝낸다.

        - 없는 계정: AccountNotFoundError (404)
        - 내 계정의 롤·계정 관리 권한·사용 여부를 바꿈: OwnAccountChangeNotAllowedError (422)
        - 새로 고른 센터가 운영하지 않음: CenterNotOperatingError (422)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            target = await self.repository.get_account(account_id)
            if target is None:
                raise AccountNotFoundError()
            changes = {
                name: value for name, value in values.items() if getattr(target, name) != value
            }
            if target.id == account.id and changes.keys() & _OWN_LOCKED_FIELDS:
                raise OwnAccountChangeNotAllowedError()
            # 센터를 바꿀 때만 운영 여부를 본다.
            # 이미 소속된 센터가 운영을 멈춰도 이름 같은 다른 칸은 고칠 수 있다.
            if changes.get("center_id") is not None:
                await self.center_service.ensure_center_operating(changes["center_id"])
            if changes:
                before_value = {name: getattr(target, name) for name in changes}
                await self.repository.update_account(target, changes)
                if changes.get("is_active") is False:
                    await self.repository.clear_refresh_token(target.id)
                await self.audit_service.record(
                    AuditEntry(
                        action=AuditAction.ACCOUNT_UPDATED,
                        actor=account_actor(account),
                        target_type=AuditTargetType.ACCOUNT,
                        target_id=str(target.id),
                        before_value=before_value,
                        after_value=changes,
                        ip_address=client.ip_address,
                        user_agent=client.user_agent,
                    )
                )
        return await self.get_account_detail(account_id)

    async def get_account_id_by_email(self, email: str) -> int | None:
        """이메일로 계정 번호만 찾는다. 없으면 None.

        비밀번호를 보지 않은 사건(잠긴 동안 로그인)의 감사 기록 대상에 쓴다.
        """
        account = await self.repository.get_account_by_email(email)
        return None if account is None else account.id

    async def verify_login(self, email: str, password: str, *, inactive_days: int) -> LoginCheck:
        """이메일 → 비밀번호 → 사용 여부 → 미사용 순서로 확인하고 처음 걸린 것을 돌려준다.

        오류를 내지 않는다. 오류와 감사 기록은 로그인을 맡은 쪽(auth)이 결과를 보고 한다.
        사용 여부·미사용을 비밀번호 뒤에 보아, 틀린 비밀번호로는 계정 상태를 알 수 없게 한다.
        inactive_days: 이 날수보다 오래 접속하지 않았으면 미사용이다.
        """
        account = await self.repository.get_account_by_email(email)
        if account is None:
            return LoginCheck(outcome=LoginCheckOutcome.UNKNOWN_EMAIL)
        # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
        if not await asyncio.to_thread(verify_password, password, account.password_hash):
            return LoginCheck(outcome=LoginCheckOutcome.WRONG_CREDENTIAL, account_id=account.id)
        if not account.is_active:
            return LoginCheck(outcome=LoginCheckOutcome.STOPPED, account_id=account.id)
        if _is_inactive(account, datetime.now(UTC), inactive_days):
            return LoginCheck(outcome=LoginCheckOutcome.INACTIVE, account_id=account.id)
        login_account = LoginAccount(
            id=account.id,
            user_key=account.user_key,
            name=account.name,
            account_role=account.account_role,
            center_id=account.center_id,
            is_password_change_required=account.is_password_change_required,
            has_active_session=_has_active_session(account),
            is_totp_registered=_is_totp_registered(account),
            is_totp_setup_required=_is_totp_setup_required(account),
        )
        return LoginCheck(
            outcome=LoginCheckOutcome.PASSED, account_id=account.id, account=login_account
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

    async def get_session_account(
        self, user_key: str, *, inactive_days: int
    ) -> SessionAccount | None:
        """토큰의 계정. 없으면 None.

        inactive_days: 이 날수보다 오래 접속하지 않았으면 is_inactive 가 참이다.
        """
        account = await self.repository.get_account_by_user_key(user_key)
        if account is None:
            return None
        return SessionAccount(
            id=account.id,
            user_key=account.user_key,
            name=account.name,
            account_role=account.account_role,
            center_id=account.center_id,
            is_active=account.is_active,
            is_account_manager=account.is_account_manager,
            is_password_change_required=account.is_password_change_required,
            refresh_token_hash=account.refresh_token_hash,
            is_totp_registered=_is_totp_registered(account),
            is_totp_setup_required=_is_totp_setup_required(account),
            is_inactive=_is_inactive(account, datetime.now(UTC), inactive_days),
        )

    async def register_totp(self, data: TotpRegistrationData) -> bool:
        """2차 인증을 등록한다. 이미 등록한 계정이면 아무것도 바꾸지 않고 False.

        비밀값 확인·암호화와 감사 기록은 로그인을 맡은 쪽(auth)이 한다.
        """
        return await self.repository.update_totp_registration(data)

    async def get_totp_credential(self, account_id: int) -> TotpCredential | None:
        """2차 인증 비밀값(암호화된 값)과 마지막으로 쓴 시간 구간. 등록하지 않았으면 None."""
        account = await self.repository.get_account(account_id)
        if account is None or account.totp_secret_encrypted is None:
            return None
        return TotpCredential(
            totp_secret_encrypted=account.totp_secret_encrypted,
            last_used_step=account.totp_last_used_step,
        )

    async def record_totp_use(self, account_id: int, step: int) -> bool:
        """쓴 번호의 시간 구간을 남긴다. 그 구간이나 그 뒤의 번호를 이미 썼으면 False (재사용).

        트랜잭션 안에서 부른다.
        """
        return await self.repository.update_totp_last_used_step(account_id, step)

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

    async def check_password_change(
        self, account_id: int, current_password: str, new_password: str, *, history_count: int
    ) -> PasswordChangeCheck:
        """현재 비밀번호 → 최근 비밀번호 순서로 확인하고 처음 걸린 것을 돌려준다.

        history_count: 다시 쓰지 못하는 비밀번호 개수. 현재 비밀번호를 포함한다.
        오류를 내지 않는다. 오류와 감사 기록은 비밀번호 변경을 맡은 쪽(auth)이 결과를 보고 한다.
        새 비밀번호의 작성 규칙은 요청 스키마가 먼저 검사한다.
        """
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        was_change_required = account.is_password_change_required
        # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
        if not await asyncio.to_thread(verify_password, current_password, account.password_hash):
            return PasswordChangeCheck(
                outcome=PasswordChangeOutcome.WRONG_CREDENTIAL,
                was_change_required=was_change_required,
            )
        previous_hashes = await self.repository.find_password_history_hashes(
            account_id, limit=history_count - 1
        )
        for recent_hash in [account.password_hash, *previous_hashes]:
            if await asyncio.to_thread(verify_password, new_password, recent_hash):
                return PasswordChangeCheck(
                    outcome=PasswordChangeOutcome.CREDENTIAL_REUSED,
                    was_change_required=was_change_required,
                )
        return PasswordChangeCheck(
            outcome=PasswordChangeOutcome.PASSED, was_change_required=was_change_required
        )

    async def change_password(
        self,
        account_id: int,
        new_password: str,
        *,
        history_count: int,
        refresh_token_hash: str,
        refresh_token_expires_at: datetime,
    ) -> None:
        """비밀번호를 바꾸고, 바뀌기 전 비밀번호를 이력에 넣고, 새 리프레시 토큰을 넣는다.

        확인(check_password_change)을 통과한 뒤 부른다. 부르는 쪽이 트랜잭션으로 감싼다.
        이력은 현재 비밀번호를 뺀 history_count - 1 개만 남기고 오래된 것은 지운다.
        비밀번호 변경 필요 여부는 거짓이 된다.
        """
        # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
        password_hash = await asyncio.to_thread(hash_password, new_password)
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        await self._keep_previous_password(account_id, account.password_hash, history_count)
        await self.repository.update_password(
            account_id,
            PasswordUpdateData(
                password_hash=password_hash,
                refresh_token_hash=refresh_token_hash,
                refresh_token_expires_at=refresh_token_expires_at,
            ),
        )

    async def reset_password(
        self,
        account_id: int,
        request: AccountPasswordResetRequest,
        account: CurrentAccount,
        client: ClientInfo,
        *,
        history_count: int,
    ) -> AccountDetailResponse:
        """계정 관리자가 다른 계정의 비밀번호를 초기화한다.

        초기화 전 비밀번호는 이력에 넣는다. 넣지 않으면 다음 변경에서 그 비밀번호로 되돌릴 수 있다.
        초기화 비밀번호는 화면이 무작위로 만들어 이력과 겹치는지 보지 않는다.
        다음 로그인 때 비밀번호를 바꾸게 하고 그 계정의 로그인을 끝낸다. 로그인 잠금은 풀지 않는다.

        - 없는 계정: AccountNotFoundError (404)
        - 내 계정: OwnAccountChangeNotAllowedError (422)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            target = await self.repository.get_account(account_id)
            if target is None:
                raise AccountNotFoundError()
            if target.id == account.id:
                raise OwnAccountChangeNotAllowedError()
            # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌려 다른 요청을 막지 않는다.
            password_hash = await asyncio.to_thread(hash_password, request.password)
            await self._keep_previous_password(target.id, target.password_hash, history_count)
            await self.repository.reset_password(
                target.id, password_hash, is_password_change_required=True
            )
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.CREDENTIAL_RESET,
                    actor=account_actor(account),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(target.id),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )
        return await self.get_account_detail(account_id)

    async def reset_totp(
        self, account_id: int, account: CurrentAccount, client: ClientInfo
    ) -> None:
        """계정 관리자가 다른 계정의 2차 인증을 지운다 (LG-05). 그 계정의 로그인을 끝낸다.

        관리자는 다음 로그인 때 다시 등록해야 하고, 병원 담당자는 등록하지 않은 상태가 된다.
        등록하지 않은 계정이면 아무것도 바꾸지 않고 기록도 남기지 않는다.
        동시에 누른 두 재설정 가운데 하나만 기록되게 하려는 것이다.

        - 없는 계정: AccountNotFoundError (404)
        - 내 계정: OwnAccountChangeNotAllowedError (422)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            target = await self.repository.get_account(account_id)
            if target is None:
                raise AccountNotFoundError()
            if target.id == account.id:
                raise OwnAccountChangeNotAllowedError()
            if not await self.repository.delete_totp_registration(target.id):
                return
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.TOTP_RESET,
                    actor=account_actor(account),
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(target.id),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )

    async def unlock_account(
        self, account_id: int, account: CurrentAccount, client: ClientInfo
    ) -> None:
        """계정 관리자가 로그인 잠금과 미사용 차단을 푼다. 사용 중지는 풀지 않는다.

        그 이메일의 잠금(시간이 지나면 풀리는 잠금 포함)과 실패를 지우고,
        미사용 기간을 지금부터 다시 센다. 잠겨 있지 않아도 같은 일을 하고 기록을 남긴다.

        - 없는 계정: AccountNotFoundError (404)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            target = await self.repository.get_account(account_id)
            if target is None:
                raise AccountNotFoundError()
            await self._unlock(target, account_actor(account), client=client)

    async def restore_account_manager(
        self, email: str, new_password: str, *, history_count: int
    ) -> Account:
        """서버 명령: 계정 관리자가 모두 잠겼을 때 비밀번호를 새로 넣고 잠금을 푼다.

        계정 관리 권한이 있는 계정만 푼다. 사용 중지는 풀지 않는다.
        서버 담당자가 직접 정한 비밀번호라 다음 로그인 때 바꾸게 하지 않고,
        본인 변경과 같이 지금·최근 비밀번호는 쓸 수 없다.
        그 계정의 지금 로그인은 끝난다. 감사 기록의 한 사람은 SYSTEM 이다.
        새 비밀번호의 작성 규칙은 부르는 쪽이 먼저 본다.

        - 없는 이메일: AccountNotFoundError
        - 계정 관리 권한이 없음: AccountNotManagerError
        - 지금 또는 최근 비밀번호와 같음: AccountPasswordReusedError
        """
        async with in_transaction(DEFAULT_CONNECTION):
            target = await self.repository.get_account_by_email(email)
            if target is None:
                raise AccountNotFoundError()
            if not target.is_account_manager:
                raise AccountNotManagerError()
            previous_hashes = await self.repository.find_password_history_hashes(
                target.id, limit=history_count - 1
            )
            for recent_hash in [target.password_hash, *previous_hashes]:
                # bcrypt 는 CPU 를 오래 쓰므로 다른 스레드에서 돌린다.
                if await asyncio.to_thread(verify_password, new_password, recent_hash):
                    raise AccountPasswordReusedError()
            password_hash = await asyncio.to_thread(hash_password, new_password)
            await self._keep_previous_password(target.id, target.password_hash, history_count)
            await self.repository.reset_password(
                target.id, password_hash, is_password_change_required=False
            )
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.CREDENTIAL_RESET,
                    actor=SYSTEM_ACTOR,
                    target_type=AuditTargetType.ACCOUNT,
                    target_id=str(target.id),
                    reason=AuditReason.SERVER_COMMAND,
                )
            )
            await self._unlock(target, SYSTEM_ACTOR, reason=AuditReason.SERVER_COMMAND)
        return target

    async def _unlock(
        self,
        target: Account,
        actor: AuditActor,
        *,
        client: ClientInfo | None = None,
        reason: str | None = None,
    ) -> None:
        """그 이메일의 잠금·실패를 지우고 미사용 기간을 지금부터 다시 센다. 기록을 남긴다.

        부르는 쪽이 트랜잭션으로 감싼다.
        """
        now = datetime.now(UTC)
        locked_emails = await self.login_lock_service.find_locked_emails([target.email])
        before_value = {
            "is_locked": target.email.lower() in locked_emails,
            "is_inactive": _is_inactive(target, now, self.settings.account_inactive_days),
        }
        await self.login_lock_service.release(target.email)
        await self.repository.update_inactivity_released_at(target.id, now)
        await self.audit_service.record(
            AuditEntry(
                action=AuditAction.LOGIN_UNLOCKED,
                actor=actor,
                target_type=AuditTargetType.ACCOUNT,
                target_id=str(target.id),
                reason=reason,
                before_value=before_value,
                ip_address=client.ip_address if client else None,
                user_agent=client.user_agent if client else None,
            )
        )

    async def _keep_previous_password(
        self, account_id: int, previous_hash: str, history_count: int
    ) -> None:
        """바뀌기 전 비밀번호를 이력에 넣고, 현재 비밀번호를 뺀 history_count - 1 개만 남긴다."""
        previous_count = history_count - 1
        if previous_count > 0:
            await self.repository.create_password_history(account_id, previous_hash)
        await self.repository.delete_old_password_histories(account_id, keep_count=previous_count)

    async def list_accounts(self, query: AccountListQuery) -> PageResponse[AccountListItem]:
        now = datetime.now(UTC)
        inactive_days = self.settings.account_inactive_days
        login_block = None
        if query.is_login_blocked is not None:
            login_block = AccountLoginBlockFilter(
                is_blocked=query.is_login_blocked,
                locked_emails=await self.login_lock_service.find_all_locked_emails(),
                inactive_before=now - timedelta(days=inactive_days),
            )
        page = await self.repository.find_accounts_paged(
            query,
            search=query.search,
            center_id=query.center_id,
            account_role=query.account_role,
            access_service=query.access_service,
            is_active=query.is_active,
            is_account_manager=query.is_account_manager,
            login_block=login_block,
        )
        # 한 페이지의 잠금을 한 번에 조회한다 (계정마다 조회하지 않는다).
        locked_emails = await self.login_lock_service.find_locked_emails(
            [account.email for account in page.items]
        )
        return to_page_response(
            page,
            lambda account: _to_list_item(
                account,
                is_locked=account.email.lower() in locked_emails,
                is_inactive=_is_inactive(account, now, inactive_days),
            ),
        )

    async def get_account_detail(self, account_id: int) -> AccountDetailResponse:
        """계정 상세. 없으면 AccountNotFoundError (404)."""
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        return await self._to_detail(account)

    async def _to_detail(self, account: Account) -> AccountDetailResponse:
        """계정 상세로 바꾼다. 잠금 여부는 잠금 서비스에 묻고, 미사용 여부는 지금 계산한다."""
        locked_emails = await self.login_lock_service.find_locked_emails([account.email])
        return _to_detail_response(
            account,
            is_locked=account.email.lower() in locked_emails,
            is_inactive=_is_inactive(
                account, datetime.now(UTC), self.settings.account_inactive_days
            ),
        )

    async def get_account(self, account_id: int) -> AccountResponse:
        account = await self.repository.get_account(account_id)
        if account is None:
            raise AccountNotFoundError()
        return _to_response(account)


# 내 계정에서 바꿀 수 없는 칸. 스스로 권한을 잃거나 넓히지 못하게 한다.
# 이름·전화번호는 내 계정도 고칠 수 있다.
_OWN_LOCKED_FIELDS = frozenset({"account_role", "is_account_manager", "is_active"})


def _to_center(account: Account) -> AccountCenter | None:
    # 센터 칸 이름이 모델과 달라(name_kor → name) 직접 바꾼다.
    center = account.center
    if center is None:
        return None
    return AccountCenter(id=center.id, name=center.name_kor, code=center.code)


def _to_list_item(account: Account, *, is_locked: bool, is_inactive: bool) -> AccountListItem:
    """계정 목록의 한 줄로 바꾼다. 소속 센터를 함께 조회한 계정이어야 한다."""
    return AccountListItem(
        id=account.id,
        user_key=account.user_key,
        account_role=account.account_role,
        access_service=account.access_service,
        center=_to_center(account),
        name=account.name,
        email=account.email,
        last_visit_at=account.last_visit_at,
        is_active=account.is_active,
        is_account_manager=account.is_account_manager,
        is_locked=is_locked,
        is_inactive=is_inactive,
        is_totp_registered=_is_totp_registered(account),
    )


def _created_values(data: AccountCreateData) -> dict[str, Any]:
    """만들기 감사 기록의 새 값. 비밀번호 해시·계정 키는 넣지 않는다."""
    return {
        "email": data.email,
        "name": data.name,
        "phone_number": data.phone_number,
        "account_role": data.account_role,
        "access_service": data.access_service,
        "center_id": data.center_id,
        "is_account_manager": data.is_account_manager,
        "is_active": data.is_active,
        "is_password_change_required": data.is_password_change_required,
    }


def _to_detail_response(
    account: Account, *, is_locked: bool, is_inactive: bool
) -> AccountDetailResponse:
    """계정 상세로 바꾼다. 소속 센터를 함께 조회한 계정이어야 한다."""
    return AccountDetailResponse(
        id=account.id,
        user_key=account.user_key,
        account_role=account.account_role,
        access_service=account.access_service,
        center=_to_center(account),
        name=account.name,
        email=account.email,
        phone_number=account.phone_number,
        is_active=account.is_active,
        is_account_manager=account.is_account_manager,
        is_password_change_required=account.is_password_change_required,
        is_locked=is_locked,
        is_inactive=is_inactive,
        is_totp_registered=_is_totp_registered(account),
        last_visit_at=account.last_visit_at,
        last_visit_ip_address=account.last_visit_ip_address,
        last_visit_user_agent=account.last_visit_user_agent,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


def _to_response(account: Account) -> AccountResponse:
    """계정 응답으로 바꾼다. 소속 센터를 함께 조회한 계정이어야 한다 (repository 가 가져온다)."""
    return AccountResponse(
        id=account.id,
        user_key=account.user_key,
        email=account.email,
        name=account.name,
        account_role=account.account_role,
        access_service=account.access_service,
        center=_to_center(account),
        is_active=account.is_active,
        is_account_manager=account.is_account_manager,
        is_password_change_required=account.is_password_change_required,
        is_totp_registered=_is_totp_registered(account),
        is_totp_setup_required=_is_totp_setup_required(account),
        last_visit_at=account.last_visit_at,
    )


def _is_inactive(account: Account, now: datetime, inactive_days: int) -> bool:
    """오래 접속하지 않아 막을 계정인지 (보안 점검표 AC-05). 상태를 저장하지 않고 요청 때 계산한다.

    마지막 접속, 만든 시각, 관리자가 차단을 푼 시각 가운데 가장 늦은 것부터
    inactive_days 일보다 오래 지났으면 막는다. 한 번도 접속하지 않았으면 만든 시각부터 센다.
    """
    started_at = max(
        moment
        for moment in (account.last_visit_at, account.created_at, account.inactivity_released_at)
        if moment is not None
    )
    return now - started_at > timedelta(days=inactive_days)


def _is_totp_registered(account: Account) -> bool:
    return account.totp_registered_at is not None


def _is_totp_setup_required(account: Account) -> bool:
    """관리자는 2차 인증이 필수다. 병원 담당자는 선택이라 등록하지 않아도 거짓 (LG-03)."""
    return account.account_role == AccountRole.ADMIN and not _is_totp_registered(account)


def _has_active_session(account: Account) -> bool:
    """리프레시 토큰 해시가 있고 그 토큰이 아직 끝나지 않았으면 로그인된 곳이 있다."""
    expires_at = account.refresh_token_expires_at
    return (
        bool(account.refresh_token_hash)
        and expires_at is not None
        and expires_at > datetime.now(UTC)
    )
