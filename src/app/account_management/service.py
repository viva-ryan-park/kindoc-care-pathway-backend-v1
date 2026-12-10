from datetime import UTC, datetime, timedelta

from app.account_management.schemas import AccountListQuery, ManagedAccountResponse
from app.accounts.schemas import AccountDetailResponse
from app.accounts.service import AccountService
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings
from app.core.pagination import PageParams
from app.core.responses import PageResponse


class AccountManagementService:
    """관리자의 계정 관리 (SFR-002). 계정과 로그인 세션을 함께 다룬다.

    계정 service 가 인증 service 를 부르면 서로를 부르게 되므로(인증이 계정을 부른다),
    둘을 함께 쓰는 관리 기능은 이 도메인에 둔다.
    """

    def __init__(
        self,
        account_service: AccountService,
        auth_session_service: AuthSessionService,
        settings: Settings,
    ) -> None:
        self.account_service = account_service
        self.auth_session_service = auth_session_service
        self.settings = settings

    async def list_accounts(
        self, query: AccountListQuery, params: PageParams
    ) -> PageResponse[ManagedAccountResponse]:
        page = await self.account_service.find_accounts_paged(
            params, keyword=query.keyword, center_id=query.center_id, status=query.status
        )
        # 잠금은 한 페이지의 아이디를 한 번에 조회한다. 계정마다 부르지 않는다.
        locked_emails = await self.auth_session_service.find_locked_emails(
            [account.email for account in page.items]
        )
        now = datetime.now(UTC)
        return PageResponse[ManagedAccountResponse](
            items=[self._to_response(account, locked_emails, now) for account in page.items],
            page_data=page.page_data,
        )

    async def get_account(self, account_id: int) -> ManagedAccountResponse:
        """없으면 AccountNotFoundError."""
        account = await self.account_service.get_account_detail(account_id)
        locked_emails = await self.auth_session_service.find_locked_emails([account.email])
        return self._to_response(account, locked_emails, datetime.now(UTC))

    def _to_response(
        self, account: AccountDetailResponse, locked_emails: set[str], now: datetime
    ) -> ManagedAccountResponse:
        inactive_period = timedelta(days=self.settings.account_inactive_days)
        return ManagedAccountResponse(
            id=account.id,
            email=account.email,
            name=account.name,
            account_type=account.account_type,
            center_id=account.center_id,
            status=account.status,
            last_login_at=account.last_login_at,
            last_active_at=account.last_active_at,
            # 로그인에서 막는 규칙과 같다 (auth_sessions 의 로그인 확인).
            is_inactive=now - account.last_active_at > inactive_period,
            is_locked=account.email in locked_emails,
            is_totp_registered=account.is_totp_registered,
            created_at=account.created_at,
        )
