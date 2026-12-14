"""CheckupCenterService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from unittest.mock import AsyncMock

import pytest
from fastapi_pagination import Page
from pytest_mock import MockerFixture

from app.checkup_centers.exceptions import (
    CenterCodeDuplicatedError,
    CheckupCenterNotFoundError,
    HospitalCategoryNotFoundError,
)
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.schemas import CheckupCenterListQuery
from app.checkup_centers.service import CheckupCenterService
from app.db.models import CenterGroup, CheckupCenter, HospitalCategory


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(CheckupCenterRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> CheckupCenterService:
    return CheckupCenterService(repository)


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
        hospital_category=category,
        tel="0212345678",
        address_full="서울 강남구 테헤란로 123, 5층",
        is_operation=is_operation,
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
