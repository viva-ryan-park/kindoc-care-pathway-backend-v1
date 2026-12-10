"""AccountManagementService 단위 테스트 — 계정·인증 service 를 mock 으로 바꿔 규칙만 본다."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr
from pytest_mock import MockerFixture

from app.account_management.schemas import AccountListQuery
from app.account_management.service import AccountManagementService
from app.accounts.exceptions import AccountNotFoundError
from app.accounts.schemas import AccountDetailResponse
from app.accounts.service import AccountService
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings
from app.core.pagination import PageParams
from app.core.responses import PageData, PageResponse
from app.enums.accounts import AccountStatus
from tests.factories.accounts import build_account

_INACTIVE_DAYS = 90
_JWT_SECRET = "unit-test-only-jwt-secret-0123456789abcdef"  # pragma: allowlist secret
_TOTP_KEY = "NOrn7lELhmlpO_dt3jvaWPoR4aG1RxdGjnc9LdaZTAs="  # pragma: allowlist secret


@pytest.fixture
def account_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccountService, instance=True)
    return mock


@pytest.fixture
def auth_session_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuthSessionService, instance=True)
    mock.find_locked_emails.return_value = set()
    return mock


@pytest.fixture
def service(
    account_service: AsyncMock, auth_session_service: AsyncMock
) -> AccountManagementService:
    settings = Settings(
        database_url="mysql://unit:unit@127.0.0.1:1/unit",  # pragma: allowlist secret
        jwt_secret=SecretStr(_JWT_SECRET),
        totp_encryption_key=SecretStr(_TOTP_KEY),
        account_inactive_days=_INACTIVE_DAYS,
    )
    return AccountManagementService(account_service, auth_session_service, settings)


def _detail(id: int, *, last_login_days_ago: float) -> AccountDetailResponse:
    account = build_account(id=id, email=f"user{id}@example.com")
    now = datetime.now(UTC)
    account.created_at = now - timedelta(days=400)
    account.last_login_at = now - timedelta(days=last_login_days_ago)
    return AccountDetailResponse.model_validate(account)


def _page(*accounts: AccountDetailResponse) -> PageResponse[AccountDetailResponse]:
    return PageResponse[AccountDetailResponse](
        items=list(accounts),
        page_data=PageData(page=1, pages=1, size=20, total=len(accounts)),
    )


async def test_list_accounts_passes_filters_and_keeps_page(
    service: AccountManagementService, account_service: AsyncMock
) -> None:
    account_service.find_accounts_paged.return_value = _page(_detail(1, last_login_days_ago=1))
    query = AccountListQuery(keyword="홍길", center_id=3, status=AccountStatus.STOPPED)
    params = PageParams(page=2, size=10)

    result = await service.list_accounts(query, params)

    account_service.find_accounts_paged.assert_awaited_once_with(
        params, keyword="홍길", center_id=3, status=AccountStatus.STOPPED
    )
    assert result.page_data.total == 1
    assert [item.id for item in result.items] == [1]


async def test_list_accounts_marks_inactive_after_inactive_days(
    service: AccountManagementService, account_service: AsyncMock
) -> None:
    account_service.find_accounts_paged.return_value = _page(
        _detail(1, last_login_days_ago=_INACTIVE_DAYS - 1),
        _detail(2, last_login_days_ago=_INACTIVE_DAYS + 1),
    )

    result = await service.list_accounts(AccountListQuery(), PageParams())

    assert [item.is_inactive for item in result.items] == [False, True]


async def test_list_accounts_checks_locks_once_for_page(
    service: AccountManagementService,
    account_service: AsyncMock,
    auth_session_service: AsyncMock,
) -> None:
    account_service.find_accounts_paged.return_value = _page(
        _detail(1, last_login_days_ago=1), _detail(2, last_login_days_ago=1)
    )
    auth_session_service.find_locked_emails.return_value = {"user2@example.com"}

    result = await service.list_accounts(AccountListQuery(), PageParams())

    auth_session_service.find_locked_emails.assert_awaited_once_with(
        ["user1@example.com", "user2@example.com"]
    )
    assert [item.is_locked for item in result.items] == [False, True]


async def test_get_account_returns_lock_and_inactive_state(
    service: AccountManagementService,
    account_service: AsyncMock,
    auth_session_service: AsyncMock,
) -> None:
    account_service.get_account_detail.return_value = _detail(
        5, last_login_days_ago=_INACTIVE_DAYS + 1
    )
    auth_session_service.find_locked_emails.return_value = {"user5@example.com"}

    result = await service.get_account(5)

    auth_session_service.find_locked_emails.assert_awaited_once_with(["user5@example.com"])
    assert (result.id, result.is_inactive, result.is_locked) == (5, True, True)
    assert result.last_login_at is not None


async def test_get_account_missing_raises_not_found(
    service: AccountManagementService, account_service: AsyncMock
) -> None:
    account_service.get_account_detail.side_effect = AccountNotFoundError()

    with pytest.raises(AccountNotFoundError):
        await service.get_account(99)
