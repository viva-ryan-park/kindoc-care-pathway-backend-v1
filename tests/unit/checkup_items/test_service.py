"""CheckupItemService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from contextlib import nullcontext
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture
from tortoise.exceptions import IntegrityError

from app.audit_logs.schemas import AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_items.exceptions import (
    LargeCheckupCodeDuplicatedError,
    LargeCheckupNotFoundError,
    MiddleCheckupCodeDuplicatedError,
    MiddleCheckupNotFoundError,
)
from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.schemas import (
    LargeCheckupCreateData,
    LargeCheckupCreateRequest,
    LargeCheckupResponse,
    LargeCheckupTreeItem,
    LargeCheckupTreeQuery,
    LargeCheckupUpdateRequest,
    MiddleCheckupCreateData,
    MiddleCheckupCreateRequest,
    MiddleCheckupResponse,
    MiddleCheckupTreeItem,
    MiddleCheckupUpdateRequest,
    SmallCheckupListItem,
    SmallCheckupListQuery,
    SmallCheckupMiddleSummary,
)
from app.checkup_items.service import CheckupItemService
from app.db.models import LargeCheckup, MiddleCheckup, SmallCheckup
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType

_ADMIN = CurrentAccount(
    id=1,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="김관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=False,
    is_password_change_required=False,
)
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(CheckupItemRepository, instance=True)
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.checkup_items.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def service(repository: AsyncMock, audit_service: AsyncMock) -> CheckupItemService:
    return CheckupItemService(repository, audit_service)


def _entry(
    action: AuditAction,
    target_id: int,
    *,
    target_type: AuditTargetType = AuditTargetType.LARGE_CHECKUP,
    before_value: dict[str, object] | None = None,
    after_value: dict[str, object] | None = None,
) -> AuditEntry:
    return AuditEntry(
        action=action,
        actor=account_actor(_ADMIN),
        target_type=target_type,
        target_id=str(target_id),
        before_value=before_value,
        after_value=after_value,
        ip_address="203.0.113.5",
        user_agent="Chrome/1",
    )


def _create_request(**fields: object) -> LargeCheckupCreateRequest:
    values: dict[str, object] = {"code": "CA36", "name": "기타 검사"}
    return LargeCheckupCreateRequest.model_validate(values | fields, by_name=True)


def _update_request(**fields: object) -> LargeCheckupUpdateRequest:
    return LargeCheckupUpdateRequest.model_validate(fields, by_name=True)


async def test_list_large_checkups_groups_middles_under_large(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.find_large_checkups.return_value = [
        LargeCheckup(id=1, code="CA1", name="혈액"),
        LargeCheckup(id=2, code="CA2", name="소변"),
    ]
    repository.find_middle_checkups.return_value = [
        MiddleCheckup(id=10, code="EX1", name="지질", large_checkup_id=1),
        MiddleCheckup(id=11, code="EX2", name="간", large_checkup_id=1),
    ]

    result = await service.list_large_checkups(LargeCheckupTreeQuery())

    assert result == [
        LargeCheckupTreeItem(
            id=1,
            code="CA1",
            name="혈액",
            middle_checkups=[
                MiddleCheckupTreeItem(id=10, code="EX1", name="지질"),
                MiddleCheckupTreeItem(id=11, code="EX2", name="간"),
            ],
        ),
        LargeCheckupTreeItem(id=2, code="CA2", name="소변", middle_checkups=[]),
    ]


async def test_list_large_checkups_no_large_returns_empty(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.find_large_checkups.return_value = []
    repository.find_middle_checkups.return_value = []

    result = await service.list_large_checkups(LargeCheckupTreeQuery())

    assert result == []


@pytest.mark.parametrize(("search", "expected"), [("CA1", "CA1"), ("  ", None), (None, None)])
async def test_list_large_checkups_passes_search_blank_as_none(
    service: CheckupItemService,
    repository: AsyncMock,
    search: str | None,
    expected: str | None,
) -> None:
    repository.find_large_checkups.return_value = []
    repository.find_middle_checkups.return_value = []

    await service.list_large_checkups(
        LargeCheckupTreeQuery.model_validate({"search": search}, by_name=True)
    )

    repository.find_large_checkups.assert_awaited_once_with(search=expected)
    repository.find_middle_checkups.assert_awaited_once_with(search=expected)


async def test_create_large_checkup_new_code_saves_and_records(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.exists_large_checkup_code.return_value = False
    repository.create_large_checkup.return_value = LargeCheckup(
        id=36, code="CA36", name="기타 검사"
    )

    result = await service.create_large_checkup(_create_request(), _ADMIN, _CLIENT)

    assert result == LargeCheckupResponse(id=36, code="CA36", name="기타 검사")
    repository.create_large_checkup.assert_awaited_once_with(
        LargeCheckupCreateData(code="CA36", name="기타 검사")
    )
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.LARGE_CHECKUP_CREATED,
            36,
            after_value={"code": "CA36", "name": "기타 검사"},
        )
    )


async def test_create_large_checkup_existing_code_raises_conflict(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.exists_large_checkup_code.return_value = True

    with pytest.raises(LargeCheckupCodeDuplicatedError):
        await service.create_large_checkup(_create_request(), _ADMIN, _CLIENT)

    repository.create_large_checkup.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_create_large_checkup_integrity_error_raises_conflict(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.exists_large_checkup_code.return_value = False
    repository.create_large_checkup.side_effect = IntegrityError("duplicate code")

    with pytest.raises(LargeCheckupCodeDuplicatedError):
        await service.create_large_checkup(_create_request(), _ADMIN, _CLIENT)


async def test_update_large_checkup_changed_name_saves_and_records_change(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    large = LargeCheckup(id=3, code="CA3", name="혈액")
    repository.get_large_checkup.return_value = large

    result = await service.update_large_checkup(
        3, _update_request(name="혈액 검사"), _ADMIN, _CLIENT
    )

    assert result.code == "CA3"
    repository.update_large_checkup.assert_awaited_once_with(large, {"name": "혈액 검사"})
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.LARGE_CHECKUP_UPDATED,
            3,
            before_value={"name": "혈액"},
            after_value={"name": "혈액 검사"},
        )
    )


@pytest.mark.parametrize("fields", [{"name": "혈액"}, {}])
async def test_update_large_checkup_nothing_changed_skips_save_and_record(
    service: CheckupItemService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    fields: dict[str, object],
) -> None:
    repository.get_large_checkup.return_value = LargeCheckup(id=3, code="CA3", name="혈액")

    result = await service.update_large_checkup(3, _update_request(**fields), _ADMIN, _CLIENT)

    assert result == LargeCheckupResponse(id=3, code="CA3", name="혈액")
    repository.update_large_checkup.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_update_large_checkup_unknown_id_raises_not_found(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_large_checkup.return_value = None

    with pytest.raises(LargeCheckupNotFoundError):
        await service.update_large_checkup(3, _update_request(name="혈액"), _ADMIN, _CLIENT)

    audit_service.record.assert_not_awaited()


def _middle_create_request(**fields: object) -> MiddleCheckupCreateRequest:
    values: dict[str, object] = {"code": "EX159", "name": "기타", "large_checkup_id": 1}
    return MiddleCheckupCreateRequest.model_validate(values | fields, by_name=True)


def _middle_update_request(**fields: object) -> MiddleCheckupUpdateRequest:
    return MiddleCheckupUpdateRequest.model_validate(fields, by_name=True)


def _middle() -> MiddleCheckup:
    return MiddleCheckup(id=7, code="EX7", name="지질", large_checkup_id=1)


async def test_create_middle_checkup_new_code_saves_and_records(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_large_checkup.return_value = LargeCheckup(id=1, code="CA1", name="혈액")
    repository.exists_middle_checkup_code.return_value = False
    repository.create_middle_checkup.return_value = MiddleCheckup(
        id=159, code="EX159", name="기타", large_checkup_id=1
    )

    result = await service.create_middle_checkup(_middle_create_request(), _ADMIN, _CLIENT)

    assert result == MiddleCheckupResponse(id=159, code="EX159", name="기타", large_checkup_id=1)
    repository.create_middle_checkup.assert_awaited_once_with(
        MiddleCheckupCreateData(code="EX159", name="기타", large_checkup_id=1)
    )
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.MIDDLE_CHECKUP_CREATED,
            159,
            target_type=AuditTargetType.MIDDLE_CHECKUP,
            after_value={"code": "EX159", "name": "기타", "large_checkup_id": 1},
        )
    )


async def test_create_middle_checkup_unknown_large_raises_not_found(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.get_large_checkup.return_value = None

    with pytest.raises(LargeCheckupNotFoundError):
        await service.create_middle_checkup(_middle_create_request(), _ADMIN, _CLIENT)

    repository.create_middle_checkup.assert_not_awaited()


async def test_create_middle_checkup_existing_code_raises_conflict(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_large_checkup.return_value = LargeCheckup(id=1, code="CA1", name="혈액")
    repository.exists_middle_checkup_code.return_value = True

    with pytest.raises(MiddleCheckupCodeDuplicatedError):
        await service.create_middle_checkup(_middle_create_request(), _ADMIN, _CLIENT)

    repository.create_middle_checkup.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_create_middle_checkup_integrity_error_raises_conflict(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.get_large_checkup.return_value = LargeCheckup(id=1, code="CA1", name="혈액")
    repository.exists_middle_checkup_code.return_value = False
    repository.create_middle_checkup.side_effect = IntegrityError("duplicate code")

    with pytest.raises(MiddleCheckupCodeDuplicatedError):
        await service.create_middle_checkup(_middle_create_request(), _ADMIN, _CLIENT)


async def test_update_middle_checkup_name_only_keeps_small_checkups(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    middle = _middle()
    repository.get_middle_checkup.return_value = middle

    await service.update_middle_checkup(
        7, _middle_update_request(name="지질 검사", large_checkup_id=1), _ADMIN, _CLIENT
    )

    repository.update_middle_checkup.assert_awaited_once_with(middle, {"name": "지질 검사"})
    repository.update_small_checkups_large_checkup.assert_not_awaited()
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.MIDDLE_CHECKUP_UPDATED,
            7,
            target_type=AuditTargetType.MIDDLE_CHECKUP,
            before_value={"name": "지질"},
            after_value={"name": "지질 검사"},
        )
    )


async def test_update_middle_checkup_move_large_moves_small_checkups(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    middle = _middle()
    repository.get_middle_checkup.return_value = middle
    repository.get_large_checkup.return_value = LargeCheckup(id=2, code="CA2", name="소변")

    await service.update_middle_checkup(
        7, _middle_update_request(large_checkup_id=2), _ADMIN, _CLIENT
    )

    repository.get_large_checkup.assert_awaited_once_with(2)
    repository.update_small_checkups_large_checkup.assert_awaited_once_with(7, 2)
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.MIDDLE_CHECKUP_UPDATED,
            7,
            target_type=AuditTargetType.MIDDLE_CHECKUP,
            before_value={"large_checkup_id": 1},
            after_value={"large_checkup_id": 2},
        )
    )


async def test_update_middle_checkup_unknown_large_raises_not_found(
    service: CheckupItemService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_middle_checkup.return_value = _middle()
    repository.get_large_checkup.return_value = None

    with pytest.raises(LargeCheckupNotFoundError):
        await service.update_middle_checkup(
            7, _middle_update_request(large_checkup_id=2), _ADMIN, _CLIENT
        )

    repository.update_middle_checkup.assert_not_awaited()
    audit_service.record.assert_not_awaited()


@pytest.mark.parametrize("fields", [{"name": "지질", "large_checkup_id": 1}, {}])
async def test_update_middle_checkup_nothing_changed_skips_save_and_record(
    service: CheckupItemService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    fields: dict[str, object],
) -> None:
    repository.get_middle_checkup.return_value = _middle()

    result = await service.update_middle_checkup(
        7, _middle_update_request(**fields), _ADMIN, _CLIENT
    )

    assert result == MiddleCheckupResponse(id=7, code="EX7", name="지질", large_checkup_id=1)
    repository.get_large_checkup.assert_not_awaited()
    repository.update_middle_checkup.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_update_middle_checkup_unknown_id_raises_not_found(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.get_middle_checkup.return_value = None

    with pytest.raises(MiddleCheckupNotFoundError):
        await service.update_middle_checkup(7, _middle_update_request(name="지질"), _ADMIN, _CLIENT)


async def test_list_small_checkups_passes_conditions_and_maps_items(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    middle = MiddleCheckup(id=10, code="EX1", name="지질", large_checkup_id=1)
    small = SmallCheckup(
        id=5,
        code="CH5",
        name="HDL",
        unit="mg/dL",
        is_active=True,
        is_result_use=False,
        is_evaluation_use=True,
    )
    small.middle_checkup = middle
    repository.find_small_checkups.return_value = [small]
    query = SmallCheckupListQuery.model_validate(
        {
            "large_checkup_id": 1,
            "middle_checkup_id": 10,
            "search": " ",
            "is_active": True,
            "is_result_use": False,
            "is_evaluation_use": True,
        },
        by_name=True,
    )

    result = await service.list_small_checkups(query)

    repository.find_small_checkups.assert_awaited_once_with(
        large_checkup_id=1,
        middle_checkup_id=10,
        search=None,
        is_active=True,
        is_result_use=False,
        is_evaluation_use=True,
    )
    assert result == [
        SmallCheckupListItem(
            id=5,
            code="CH5",
            name="HDL",
            middle_checkup=SmallCheckupMiddleSummary(id=10, name="지질"),
            unit="mg/dL",
            is_result_use=False,
            is_evaluation_use=True,
            is_active=True,
        )
    ]
