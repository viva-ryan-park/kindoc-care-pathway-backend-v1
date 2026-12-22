"""CheckupResultMemoService 단위 테스트 — repository·센터 service 를 mock 으로 바꿔 규칙만 본다."""

from contextlib import nullcontext
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_memos.exceptions import MemoDeleteDeniedError, MemoNotFoundError
from app.checkup_result_memos.repository import CheckupResultMemoRepository
from app.checkup_result_memos.schemas import MemoCreateRequest
from app.checkup_result_memos.service import CheckupResultMemoService
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from app.enums.checkup_results import MemoWriterType

_ADMIN = CurrentAccount(
    id=1,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="김관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=False,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)

_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultMemoRepository, instance=True)
    mock.find_dispatch.return_value = mocker.Mock(id=5, checkup_result=mocker.Mock(center_id=7))
    mock.find_memos_paged.return_value = mocker.Mock(items=[], page=1, pages=0, size=10, total=0)
    mock.create_memo.return_value = mocker.Mock(id=31)
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture
def service(
    repository: AsyncMock, audit_service: AsyncMock, mocker: MockerFixture
) -> CheckupResultMemoService:
    center_service: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    center_service.find_accessible_center_ids.return_value = None
    mocker.patch("app.checkup_result_memos.service.in_transaction", return_value=nullcontext())
    return CheckupResultMemoService(repository, center_service, audit_service)


async def test_create_memo_returns_first_page_of_own_writer(
    service: CheckupResultMemoService, repository: AsyncMock
) -> None:
    request = MemoCreateRequest.model_validate({"memo": "확인"}, by_name=True)

    await service.create_memo(10, request, _ADMIN, _CLIENT)

    repository.create_memo.assert_awaited_once_with(5, 1, MemoWriterType.ADMIN, "확인")
    _, writer_type, query = repository.find_memos_paged.await_args.args
    assert (writer_type, query.page, query.size) == (MemoWriterType.ADMIN, 1, 10)


async def test_delete_memo_missing_raises_not_found(
    service: CheckupResultMemoService, repository: AsyncMock
) -> None:
    repository.find_memo.return_value = None

    with pytest.raises(MemoNotFoundError):
        await service.delete_memo(10, 3, _ADMIN, _CLIENT)

    repository.delete_memo.assert_not_awaited()


async def test_delete_memo_of_other_raises_denied(
    service: CheckupResultMemoService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_memo.return_value = mocker.Mock(account_id=2)

    with pytest.raises(MemoDeleteDeniedError):
        await service.delete_memo(10, 3, _ADMIN, _CLIENT)

    repository.delete_memo.assert_not_awaited()


async def test_create_memo_records_audit_without_memo_text(
    service: CheckupResultMemoService, audit_service: AsyncMock
) -> None:
    request = MemoCreateRequest.model_validate({"memo": "재검 안내함"}, by_name=True)

    await service.create_memo(10, request, _ADMIN, _CLIENT)

    entry = audit_service.record.await_args.args[0]
    assert (entry.action, entry.target_type, entry.target_id) == (
        AuditAction.CHECKUP_RESULT_MEMO_CREATED,
        AuditTargetType.CHECKUP_RESULT_MEMO,
        "31",
    )
    assert (entry.actor.account_id, entry.actor.actor_type) == (1, AuditActorType.ADMIN)
    assert entry.after_value == {"checkup_result_id": 10, "writer_type": "ADMIN"}
    assert entry.before_value is None
    assert (entry.ip_address, entry.user_agent) == ("203.0.113.5", "Chrome/1")


async def test_delete_memo_records_audit_without_memo_text(
    service: CheckupResultMemoService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_memo.return_value = mocker.Mock(
        account_id=1, writer_type=MemoWriterType.HOSPITAL, memo="보호자 통화 완료"
    )

    await service.delete_memo(10, 3, _ADMIN, _CLIENT)

    repository.delete_memo.assert_awaited_once_with(3)
    entry = audit_service.record.await_args.args[0]
    assert (entry.action, entry.target_type, entry.target_id) == (
        AuditAction.CHECKUP_RESULT_MEMO_DELETED,
        AuditTargetType.CHECKUP_RESULT_MEMO,
        "3",
    )
    assert entry.before_value == {"checkup_result_id": 10, "writer_type": "HOSPITAL"}
    assert entry.after_value is None


async def test_delete_memo_denied_records_no_audit(
    service: CheckupResultMemoService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_memo.return_value = mocker.Mock(account_id=2)

    with pytest.raises(MemoDeleteDeniedError):
        await service.delete_memo(10, 3, _ADMIN, _CLIENT)

    audit_service.record.assert_not_awaited()
