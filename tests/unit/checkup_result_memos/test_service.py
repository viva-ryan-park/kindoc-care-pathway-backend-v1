"""CheckupResultMemoService 단위 테스트 — repository·센터 service 를 mock 으로 바꿔 규칙만 본다."""

from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_memos.exceptions import MemoDeleteDeniedError, MemoNotFoundError
from app.checkup_result_memos.repository import CheckupResultMemoRepository
from app.checkup_result_memos.schemas import MemoCreateRequest
from app.checkup_result_memos.service import CheckupResultMemoService
from app.enums.accounts import AccountRole
from app.enums.checkup_results import MemoWriterType

_ADMIN = CurrentAccount(
    id=1,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="김관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=False,
    is_password_change_required=False,
)


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultMemoRepository, instance=True)
    mock.find_dispatch.return_value = mocker.Mock(id=5, checkup_result=mocker.Mock(center_id=7))
    mock.find_memos_paged.return_value = mocker.Mock(items=[], page=1, pages=0, size=10, total=0)
    return mock


@pytest.fixture
def service(repository: AsyncMock, mocker: MockerFixture) -> CheckupResultMemoService:
    center_service: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    center_service.find_accessible_center_ids.return_value = None
    return CheckupResultMemoService(repository, center_service)


async def test_create_memo_returns_first_page_of_own_writer(
    service: CheckupResultMemoService, repository: AsyncMock
) -> None:
    request = MemoCreateRequest.model_validate({"memo": "확인"}, by_name=True)

    await service.create_memo(10, request, _ADMIN)

    repository.create_memo.assert_awaited_once_with(5, 1, MemoWriterType.ADMIN, "확인")
    _, writer_type, query = repository.find_memos_paged.await_args.args
    assert (writer_type, query.page, query.size) == (MemoWriterType.ADMIN, 1, 10)


async def test_delete_memo_missing_raises_not_found(
    service: CheckupResultMemoService, repository: AsyncMock
) -> None:
    repository.find_memo.return_value = None

    with pytest.raises(MemoNotFoundError):
        await service.delete_memo(10, 3, _ADMIN)

    repository.delete_memo.assert_not_awaited()


async def test_delete_memo_of_other_raises_denied(
    service: CheckupResultMemoService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_memo.return_value = mocker.Mock(account_id=2)

    with pytest.raises(MemoDeleteDeniedError):
        await service.delete_memo(10, 3, _ADMIN)

    repository.delete_memo.assert_not_awaited()
