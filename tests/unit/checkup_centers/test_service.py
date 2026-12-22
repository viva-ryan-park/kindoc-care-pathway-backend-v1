"""CheckupCenterService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from contextlib import nullcontext
from unittest.mock import AsyncMock

import pytest
from fastapi_pagination import Page
from pytest_mock import MockerFixture
from tortoise.exceptions import IntegrityError

from app.audit_logs.schemas import AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.exceptions import (
    CenterCodeDuplicatedError,
    CenterCodeNotFoundError,
    CenterInUseError,
    CenterNotOperatingError,
    CheckupCenterNotFoundError,
    HospitalCategoryNotFoundError,
)
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.schemas import (
    AccessibleCenterItem,
    CheckupCenterCreateData,
    CheckupCenterCreateRequest,
    CheckupCenterListQuery,
    CheckupCenterUpdateRequest,
)
from app.checkup_centers.service import CheckupCenterService
from app.db.models import CenterGroup, CheckupCenter, HospitalCategory
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_centers import CenterAccessScope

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
_HOSPITAL_USER = _ADMIN.model_copy(
    update={"id": 2, "name": "이담당", "account_role": AccountRole.USER, "center_id": 7}
)
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(CheckupCenterRepository, instance=True)
    return mock


@pytest.fixture
def audit_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AuditLogService, instance=True)
    return mock


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.checkup_centers.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def service(repository: AsyncMock, audit_service: AsyncMock) -> CheckupCenterService:
    return CheckupCenterService(repository, audit_service)


def _query(**fields: object) -> CheckupCenterListQuery:
    # 요청 스키마는 HTTP 로는 camelCase 만 받는다. 코드 안에서는 snake_case 이름으로 만든다.
    return CheckupCenterListQuery.model_validate(fields, by_name=True)


def _group(mocker: MockerFixture, *, id: int = 3, group_name: str = "KMI") -> CenterGroup:
    group: CenterGroup = mocker.Mock(spec=CenterGroup, id=id, group_name=group_name)
    return group


def _center(
    mocker: MockerFixture,
    *,
    id: int = 1,
    group: CenterGroup | None = None,
    is_operation: bool = True,
    access_scope: CenterAccessScope = CenterAccessScope.CENTER,
) -> CheckupCenter:
    # 관계(병원카테고리·병원대분류)가 있는 모델 객체는 Tortoise 를 띄워야 만들 수 있어 mock 을 쓴다.
    category = mocker.Mock(spec=HospitalCategory, id=11, code="HC2")
    # Mock 의 name 인자는 mock 자신의 이름이라 따로 넣는다.
    category.name = "종합병원"
    center: CheckupCenter = mocker.Mock(
        spec=CheckupCenter,
        id=id,
        code="H00001",
        name_kor="강남센터",
        group=group,
        group_id=None if group is None else group.id,
        hospital_category=category,
        hospital_category_id=category.id,
        tel="0212345678",
        address_full="서울 강남구 테헤란로 123, 5층",
        is_operation=is_operation,
        access_scope=access_scope,
    )
    return center


async def test_list_checkup_centers_category_code_filters_by_category_id(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_hospital_category_by_code.return_value = mocker.Mock(
        spec=HospitalCategory, id=11
    )
    center = _center(mocker, group=_group(mocker))
    repository.find_checkup_centers_paged.return_value = Page[CheckupCenter](
        items=[center], page=1, size=20, total=1, pages=1
    )
    query = _query(search="강남", category="HC2", is_operation=True, group_id=3, page=2, size=10)

    result = await service.list_checkup_centers(query)

    repository.get_hospital_category_by_code.assert_awaited_once_with("HC2")
    repository.find_checkup_centers_paged.assert_awaited_once_with(
        query, search="강남", hospital_category_id=11, is_operation=True, group_id=3
    )
    assert result.model_dump(by_alias=False) == {
        "items": [
            {
                "id": 1,
                "name": "강남센터",
                "code": "H00001",
                "category": "종합병원",
                "tel": "0212345678",
                "address": "서울 강남구 테헤란로 123, 5층",
                "group_name": "KMI",
                "is_operation": True,
            }
        ],
        "page_data": {"page": 1, "pages": 1, "size": 20, "total": 1},
    }


async def test_list_checkup_centers_no_category_skips_category_lookup(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    center = _center(mocker)
    repository.find_checkup_centers_paged.return_value = Page[CheckupCenter](
        items=[center], page=1, size=20, total=1, pages=1
    )
    query = _query()

    result = await service.list_checkup_centers(query)

    repository.get_hospital_category_by_code.assert_not_awaited()
    repository.find_checkup_centers_paged.assert_awaited_once_with(
        query, search=None, hospital_category_id=None, is_operation=None, group_id=None
    )
    # 병원대분류가 없으면 기존과 같이 빈 문자열.
    assert result.items[0].group_name == ""


async def test_list_checkup_centers_unknown_category_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_hospital_category_by_code.return_value = None

    with pytest.raises(HospitalCategoryNotFoundError):
        await service.list_checkup_centers(_query(category="HC99"))

    repository.find_checkup_centers_paged.assert_not_awaited()


async def test_get_checkup_center_with_group_returns_detail(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(
        mocker, id=7, group=_group(mocker), is_operation=False
    )

    result = await service.get_checkup_center(7)

    repository.get_checkup_center.assert_awaited_once_with(7)
    assert result.model_dump(by_alias=False) == {
        "id": 7,
        "name": "강남센터",
        "code": "H00001",
        "category": "종합병원",
        "tel": "0212345678",
        "address": "서울 강남구 테헤란로 123, 5층",
        "is_group": True,
        "group_name": "KMI",
        "is_operation": False,
    }


async def test_get_checkup_center_without_group_returns_empty_group_name(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker)

    result = await service.get_checkup_center(1)

    assert result.is_group is False
    assert result.group_name == ""


async def test_get_checkup_center_unknown_id_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_checkup_center.return_value = None

    with pytest.raises(CheckupCenterNotFoundError):
        await service.get_checkup_center(999)


async def test_ensure_center_code_available_new_code_passes(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.exists_checkup_center_code.return_value = False

    await service.ensure_center_code_available("H12345")

    repository.exists_checkup_center_code.assert_awaited_once_with("H12345")


async def test_ensure_center_code_available_existing_code_raises_conflict(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.exists_checkup_center_code.return_value = True

    with pytest.raises(CenterCodeDuplicatedError):
        await service.ensure_center_code_available("H12345")


async def test_list_center_groups_returns_id_and_name(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_center_groups.return_value = [
        _group(mocker, id=1, group_name="KMI"),
        _group(mocker, id=2, group_name="하나로"),
    ]

    result = await service.list_center_groups()

    assert [group.model_dump(by_alias=False) for group in result] == [
        {"id": 1, "name": "KMI"},
        {"id": 2, "name": "하나로"},
    ]


def _create_request(**fields: object) -> CheckupCenterCreateRequest:
    values: dict[str, object] = {
        "name": "강남센터",
        "code": "H00001",
        "category": "종합병원",
        "tel": "0212345678",
        "address": "서울 강남구 테헤란로 123, 5층",
        "is_group": True,
        "group_name": "KMI",
    }
    return CheckupCenterCreateRequest.model_validate(values | fields, by_name=True)


def _update_request(**fields: object) -> CheckupCenterUpdateRequest:
    return CheckupCenterUpdateRequest.model_validate(fields, by_name=True)


def _entry(
    action: AuditAction,
    target_type: AuditTargetType,
    target_id: int,
    *,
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


def _category(mocker: MockerFixture, *, id: int = 11) -> HospitalCategory:
    category: HospitalCategory = mocker.Mock(spec=HospitalCategory, id=id)
    return category


async def test_create_checkup_center_new_group_saves_center_and_records_both(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.get_hospital_category_by_name.return_value = _category(mocker)
    repository.get_or_create_center_group.return_value = (_group(mocker, id=4), True)
    repository.exists_checkup_center_code.return_value = False
    repository.create_checkup_center.return_value = _center(mocker, id=12)
    repository.get_checkup_center.return_value = _center(mocker, id=12, group=_group(mocker, id=4))

    result = await service.create_checkup_center(_create_request(), _ADMIN, _CLIENT)

    repository.get_hospital_category_by_name.assert_awaited_once_with("종합병원")
    repository.get_or_create_center_group.assert_awaited_once_with("KMI")
    repository.exists_checkup_center_code.assert_awaited_once_with("H00001")
    data = CheckupCenterCreateData(
        code="H00001",
        name_kor="강남센터",
        hospital_category_id=11,
        tel="0212345678",
        address_full="서울 강남구 테헤란로 123, 5층",
        group_id=4,
        is_operation=True,
    )
    repository.create_checkup_center.assert_awaited_once_with(data)
    assert [call.args[0] for call in audit_service.record.await_args_list] == [
        _entry(
            AuditAction.CENTER_GROUP_CREATED,
            AuditTargetType.CENTER_GROUP,
            4,
            after_value={"group_name": "KMI"},
        ),
        _entry(
            AuditAction.CENTER_CREATED,
            AuditTargetType.CHECKUP_CENTER,
            12,
            after_value={
                "code": "H00001",
                "name_kor": "강남센터",
                "hospital_category_id": 11,
                "tel": "0212345678",
                "address_full": "서울 강남구 테헤란로 123, 5층",
                "group_id": 4,
                "is_operation": True,
            },
        ),
    ]
    # 응답은 저장한 뒤 다시 읽은 센터 상세다.
    repository.get_checkup_center.assert_awaited_once_with(12)
    assert (result.id, result.is_group, result.group_name) == (12, True, "KMI")


async def test_create_checkup_center_existing_group_records_center_only(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.get_hospital_category_by_name.return_value = _category(mocker)
    repository.get_or_create_center_group.return_value = (_group(mocker, id=4), False)
    repository.exists_checkup_center_code.return_value = False
    repository.create_checkup_center.return_value = _center(mocker, id=12)
    repository.get_checkup_center.return_value = _center(mocker, id=12)

    await service.create_checkup_center(_create_request(is_operation=False), _ADMIN, _CLIENT)

    assert repository.create_checkup_center.await_args.args[0].group_id == 4
    assert repository.create_checkup_center.await_args.args[0].is_operation is False
    actions = [call.args[0].action for call in audit_service.record.await_args_list]
    assert actions == [AuditAction.CENTER_CREATED]


async def test_create_checkup_center_no_group_ignores_group_name(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_hospital_category_by_name.return_value = _category(mocker)
    repository.exists_checkup_center_code.return_value = False
    repository.create_checkup_center.return_value = _center(mocker, id=12)
    repository.get_checkup_center.return_value = _center(mocker, id=12)

    await service.create_checkup_center(
        _create_request(is_group=False, group_name="KMI"), _ADMIN, _CLIENT
    )

    repository.get_or_create_center_group.assert_not_awaited()
    assert repository.create_checkup_center.await_args.args[0].group_id is None


async def test_create_checkup_center_unknown_category_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_hospital_category_by_name.return_value = None

    with pytest.raises(HospitalCategoryNotFoundError):
        await service.create_checkup_center(_create_request(), _ADMIN, _CLIENT)

    repository.get_or_create_center_group.assert_not_awaited()
    repository.create_checkup_center.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_create_checkup_center_existing_code_raises_conflict(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_hospital_category_by_name.return_value = _category(mocker)
    repository.get_or_create_center_group.return_value = (_group(mocker, id=4), False)
    repository.exists_checkup_center_code.return_value = True

    with pytest.raises(CenterCodeDuplicatedError):
        await service.create_checkup_center(_create_request(), _ADMIN, _CLIENT)

    repository.create_checkup_center.assert_not_awaited()


async def test_create_checkup_center_integrity_error_raises_conflict(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_hospital_category_by_name.return_value = _category(mocker)
    repository.get_or_create_center_group.return_value = (_group(mocker, id=4), False)
    repository.exists_checkup_center_code.return_value = False
    repository.create_checkup_center.side_effect = IntegrityError("duplicate code")

    with pytest.raises(CenterCodeDuplicatedError):
        await service.create_checkup_center(_create_request(), _ADMIN, _CLIENT)


async def test_update_checkup_center_changed_fields_saves_and_records_only_changes(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center = _center(mocker, id=12)
    repository.get_checkup_center.return_value = center
    # 연락처는 지금 값과 같아 바뀐 칸에 들어가지 않는다.
    request = _update_request(name="강남센터2", tel="0212345678", is_operation=False)

    await service.update_checkup_center(12, request, _ADMIN, _CLIENT)

    changes = {"name_kor": "강남센터2", "is_operation": False}
    repository.update_checkup_center.assert_awaited_once_with(center, changes)
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.CENTER_UPDATED,
            AuditTargetType.CHECKUP_CENTER,
            12,
            before_value={"name_kor": "강남센터", "is_operation": True},
            after_value=changes,
        )
    )
    repository.exists_checkup_center_code.assert_not_awaited()


async def test_update_checkup_center_nothing_changed_skips_save_and_record(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=12)
    repository.get_hospital_category_by_name.return_value = _category(mocker)

    result = await service.update_checkup_center(
        12, _update_request(name="강남센터", category="종합병원"), _ADMIN, _CLIENT
    )

    repository.update_checkup_center.assert_not_awaited()
    audit_service.record.assert_not_awaited()
    assert result.id == 12


async def test_update_checkup_center_unknown_id_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_checkup_center.return_value = None

    with pytest.raises(CheckupCenterNotFoundError):
        await service.update_checkup_center(99, _update_request(name="A"), _ADMIN, _CLIENT)


async def test_update_checkup_center_code_used_by_other_raises_conflict(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=12)
    repository.exists_checkup_center_code.return_value = True

    with pytest.raises(CenterCodeDuplicatedError):
        await service.update_checkup_center(12, _update_request(code="H00002"), _ADMIN, _CLIENT)

    repository.exists_checkup_center_code.assert_awaited_once_with("H00002", exclude_center_id=12)
    repository.update_checkup_center.assert_not_awaited()


async def test_update_checkup_center_integrity_error_raises_conflict(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=12)
    repository.exists_checkup_center_code.return_value = False
    repository.update_checkup_center.side_effect = IntegrityError("duplicate code")

    with pytest.raises(CenterCodeDuplicatedError):
        await service.update_checkup_center(12, _update_request(code="H00002"), _ADMIN, _CLIENT)


async def test_update_checkup_center_group_off_clears_group(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    center = _center(mocker, id=12, group=_group(mocker, id=3))
    repository.get_checkup_center.return_value = center

    await service.update_checkup_center(
        12, _update_request(is_group=False, group_name="KMI"), _ADMIN, _CLIENT
    )

    repository.get_or_create_center_group.assert_not_awaited()
    repository.update_checkup_center.assert_awaited_once_with(center, {"group_id": None})


async def test_update_checkup_center_new_group_records_group_and_center(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center = _center(mocker, id=12, group=_group(mocker, id=3))
    repository.get_checkup_center.return_value = center
    repository.get_or_create_center_group.return_value = (
        _group(mocker, id=4, group_name="하나로"),
        True,
    )

    await service.update_checkup_center(
        12, _update_request(is_group=True, group_name="하나로"), _ADMIN, _CLIENT
    )

    repository.update_checkup_center.assert_awaited_once_with(center, {"group_id": 4})
    actions = [call.args[0].action for call in audit_service.record.await_args_list]
    assert actions == [AuditAction.CENTER_GROUP_CREATED, AuditAction.CENTER_UPDATED]


async def test_update_checkup_center_unknown_category_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=12)
    repository.get_hospital_category_by_name.return_value = None

    with pytest.raises(HospitalCategoryNotFoundError):
        await service.update_checkup_center(12, _update_request(category="없음"), _ADMIN, _CLIENT)

    repository.update_checkup_center.assert_not_awaited()


async def test_update_checkup_center_all_fields_maps_to_db_columns(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    center = _center(mocker, id=12)
    repository.get_checkup_center.return_value = center
    repository.get_hospital_category_by_name.return_value = _category(mocker, id=21)
    repository.get_or_create_center_group.return_value = (_group(mocker, id=4), False)
    repository.exists_checkup_center_code.return_value = False
    request = _update_request(
        name="강남센터2",
        code="H00002",
        category="의원",
        tel="021111",
        address="서울 서초구",
        is_group=True,
        group_name="KMI",
        is_operation=False,
    )

    await service.update_checkup_center(12, request, _ADMIN, _CLIENT)

    repository.update_checkup_center.assert_awaited_once_with(
        center,
        {
            "name_kor": "강남센터2",
            "code": "H00002",
            "hospital_category_id": 21,
            "group_id": 4,
            "tel": "021111",
            "address_full": "서울 서초구",
            "is_operation": False,
        },
    )


async def test_delete_checkup_center_deletes_and_records_values_before(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center = _center(mocker, id=12, group=_group(mocker, id=4), is_operation=False)
    repository.get_checkup_center.return_value = center

    await service.delete_checkup_center(12, _ADMIN, _CLIENT)

    repository.delete_checkup_center.assert_awaited_once_with(center)
    audit_service.record.assert_awaited_once_with(
        _entry(
            AuditAction.CENTER_DELETED,
            AuditTargetType.CHECKUP_CENTER,
            12,
            before_value={
                "code": "H00001",
                "name_kor": "강남센터",
                "hospital_category_id": 11,
                "tel": "0212345678",
                "address_full": "서울 강남구 테헤란로 123, 5층",
                "group_id": 4,
                "is_operation": False,
            },
        )
    )


async def test_delete_checkup_center_unknown_id_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock, audit_service: AsyncMock
) -> None:
    repository.get_checkup_center.return_value = None

    with pytest.raises(CheckupCenterNotFoundError):
        await service.delete_checkup_center(99, _ADMIN, _CLIENT)

    repository.delete_checkup_center.assert_not_awaited()
    audit_service.record.assert_not_awaited()


async def test_delete_checkup_center_integrity_error_raises_in_use(
    service: CheckupCenterService,
    repository: AsyncMock,
    audit_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=12)
    repository.delete_checkup_center.side_effect = IntegrityError("foreign key")

    with pytest.raises(CenterInUseError):
        await service.delete_checkup_center(12, _ADMIN, _CLIENT)

    audit_service.record.assert_not_awaited()


async def test_get_center_id_by_code_lowercase_code_finds_by_uppercase(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center_by_code.return_value = _center(mocker, id=7)

    result = await service.get_center_id_by_code("h00007")

    assert result == 7
    repository.get_checkup_center_by_code.assert_awaited_once_with("H00007")


async def test_get_center_id_by_code_unknown_code_raises_code_not_found(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_checkup_center_by_code.return_value = None

    with pytest.raises(CenterCodeNotFoundError):
        await service.get_center_id_by_code("H99")


async def test_ensure_center_operating_operating_center_passes(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=7)

    await service.ensure_center_operating(7)

    repository.get_checkup_center.assert_awaited_once_with(7)


async def test_ensure_center_operating_unknown_center_raises_not_found(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_checkup_center.return_value = None

    with pytest.raises(CheckupCenterNotFoundError):
        await service.ensure_center_operating(7)


async def test_ensure_center_operating_not_operating_raises_not_operating(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=7, is_operation=False)

    with pytest.raises(CenterNotOperatingError):
        await service.ensure_center_operating(7)


async def test_find_accessible_center_ids_admin_returns_none(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    result = await service.find_accessible_center_ids(_ADMIN)

    assert result is None
    repository.get_checkup_center.assert_not_awaited()


async def test_find_accessible_center_ids_scope_center_returns_own_center(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=7)

    result = await service.find_accessible_center_ids(_HOSPITAL_USER)

    assert result == [7]
    repository.get_checkup_center.assert_awaited_once_with(7)


async def test_find_accessible_center_ids_scope_center_with_group_returns_own_center(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=7, group=_group(mocker))

    result = await service.find_accessible_center_ids(_HOSPITAL_USER)

    assert result == [7]
    repository.find_operating_center_ids_in_group.assert_not_awaited()


async def test_find_accessible_center_ids_scope_center_group_returns_group_centers(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(
        mocker, id=7, group=_group(mocker, id=3), access_scope=CenterAccessScope.CENTER_GROUP
    )
    repository.find_operating_center_ids_in_group.return_value = [7, 8, 9]

    result = await service.find_accessible_center_ids(_HOSPITAL_USER)

    assert result == [7, 8, 9]
    repository.find_operating_center_ids_in_group.assert_awaited_once_with(3)


async def test_find_accessible_center_ids_scope_center_group_without_group_returns_own_center(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(
        mocker, id=7, access_scope=CenterAccessScope.CENTER_GROUP
    )

    result = await service.find_accessible_center_ids(_HOSPITAL_USER)

    assert result == [7]
    repository.find_operating_center_ids_in_group.assert_not_awaited()


async def test_find_accessible_center_ids_own_center_not_operating_returns_empty(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=7, is_operation=False)

    result = await service.find_accessible_center_ids(_HOSPITAL_USER)

    assert result == []


async def test_find_accessible_center_ids_without_center_returns_empty(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    account = _HOSPITAL_USER.model_copy(update={"center_id": None})

    result = await service.find_accessible_center_ids(account)

    assert result == []
    repository.get_checkup_center.assert_not_awaited()


async def test_find_accessible_center_ids_unknown_center_returns_empty(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_checkup_center.return_value = None

    result = await service.find_accessible_center_ids(_HOSPITAL_USER)

    assert result == []


async def test_list_accessible_centers_admin_returns_all_centers(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    # _center 는 병원코드 H00001, 병원명 강남센터다.
    repository.find_centers_by_ids.return_value = [
        _center(mocker, id=7),
        _center(mocker, id=8, is_operation=False),
    ]

    result = await service.list_accessible_centers(_ADMIN)

    assert result == [
        AccessibleCenterItem(id=7, code="H00001", name="강남센터", is_operation=True),
        AccessibleCenterItem(id=8, code="H00001", name="강남센터", is_operation=False),
    ]
    repository.find_centers_by_ids.assert_awaited_once_with(None)


async def test_list_accessible_centers_hospital_user_passes_accessible_ids(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.get_checkup_center.return_value = _center(mocker, id=7)
    repository.find_centers_by_ids.return_value = []

    await service.list_accessible_centers(_HOSPITAL_USER)

    repository.find_centers_by_ids.assert_awaited_once_with([7])


async def test_list_accessible_centers_no_accessible_center_returns_empty_without_query(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    repository.get_checkup_center.return_value = None

    result = await service.list_accessible_centers(_HOSPITAL_USER)

    assert result == []
    repository.find_centers_by_ids.assert_not_awaited()


async def test_find_center_names_returns_name_by_id(
    service: CheckupCenterService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_centers_by_ids.return_value = [_center(mocker, id=7)]

    result = await service.find_center_names([7, 8])

    # 지워진 센터(8)는 빠진다
    assert result == {7: "강남센터"}
    repository.find_centers_by_ids.assert_awaited_once_with([7, 8])


async def test_find_center_names_empty_ids_skips_query(
    service: CheckupCenterService, repository: AsyncMock
) -> None:
    result = await service.find_center_names([])

    assert result == {}
    repository.find_centers_by_ids.assert_not_awaited()
