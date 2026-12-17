"""센터 repository·테이블 제약 통합 테스트 (실제 MySQL)."""

from datetime import UTC, datetime, timedelta

import pytest
from tortoise.exceptions import IntegrityError

from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.schemas import CheckupCenterCreateData
from app.core.pagination import PageQuery
from app.db.models import CenterGroup, CheckupCenter
from app.enums.checkup_centers import CenterAccessScope
from tests.factories.checkup_centers import (
    create_center_group,
    create_checkup_center,
    create_hospital_category,
)


async def test_create_center_duplicated_code_raises_integrity_error() -> None:
    await create_checkup_center(code="H00001")

    with pytest.raises(IntegrityError):
        await create_checkup_center(code="H00001")


async def test_create_center_access_scope_default_is_center() -> None:
    center = await create_checkup_center()

    saved = await CheckupCenter.get(id=center.id)
    assert saved.access_scope == CenterAccessScope.CENTER


async def test_create_center_access_scope_center_group_saves() -> None:
    center = await create_checkup_center(group=await create_center_group())
    center.access_scope = CenterAccessScope.CENTER_GROUP
    await center.save()

    saved = await CheckupCenter.get(id=center.id)
    assert saved.access_scope == CenterAccessScope.CENTER_GROUP


async def test_create_group_duplicated_name_raises_integrity_error() -> None:
    await create_center_group(group_name="KMI")

    with pytest.raises(IntegrityError):
        await create_center_group(group_name="KMI")


async def test_create_group_name_differs_only_in_case_raises_integrity_error() -> None:
    # MySQL 기본 비교 규칙은 대소문자를 가리지 않아 같은 이름으로 본다.
    await create_center_group(group_name="KMI")

    with pytest.raises(IntegrityError):
        await create_center_group(group_name="kmi")


async def test_delete_group_with_center_raises_integrity_error() -> None:
    # 센터가 붙어 있는 병원대분류는 지울 수 없다 (RESTRICT).
    group = await create_center_group()
    await create_checkup_center(group=group)

    with pytest.raises(IntegrityError):
        await group.delete()


async def test_delete_hospital_category_with_center_raises_integrity_error() -> None:
    category = await create_hospital_category()
    await create_checkup_center(hospital_category=category)

    with pytest.raises(IntegrityError):
        await category.delete()


async def test_find_checkup_centers_paged_orders_by_updated_at_then_id() -> None:
    repository = CheckupCenterRepository()
    first = await create_checkup_center()
    second = await create_checkup_center()
    third = await create_checkup_center()
    # 같은 시각이면 번호가 큰 순서, 최근에 고친 센터가 맨 앞.
    same_time = datetime(2026, 1, 1, tzinfo=UTC)
    await CheckupCenter.filter(id__in=[first.id, second.id]).update(updated_at=same_time)
    await CheckupCenter.filter(id=third.id).update(updated_at=same_time - timedelta(days=1))
    await CheckupCenter.filter(id=first.id).update(updated_at=same_time + timedelta(days=1))

    page = await repository.find_checkup_centers_paged(
        PageQuery.model_validate({"page": 1, "size": 20})
    )

    assert [center.id for center in page.items] == [first.id, second.id, third.id]
    assert page.total == 3


async def test_find_checkup_centers_paged_search_matches_name_or_tel() -> None:
    repository = CheckupCenterRepository()
    by_name = await create_checkup_center(name_kor="KMI 강남센터", tel="0211112222")
    by_tel = await create_checkup_center(name_kor="여의도센터", tel="0233334444")
    await create_checkup_center(name_kor="부산센터", tel="0515556666")

    name_page = await repository.find_checkup_centers_paged(
        PageQuery.model_validate({"page": 1, "size": 20}), search="강남"
    )
    tel_page = await repository.find_checkup_centers_paged(
        PageQuery.model_validate({"page": 1, "size": 20}), search="3333"
    )

    assert [center.id for center in name_page.items] == [by_name.id]
    assert [center.id for center in tel_page.items] == [by_tel.id]


async def test_find_checkup_centers_paged_filters_combine() -> None:
    repository = CheckupCenterRepository()
    category = await create_hospital_category()
    group = await create_center_group()
    matched = await create_checkup_center(
        hospital_category=category, group=group, is_operation=False
    )
    await create_checkup_center(hospital_category=category, group=group, is_operation=True)
    await create_checkup_center(group=group, is_operation=False)
    await create_checkup_center(hospital_category=category, is_operation=False)

    page = await repository.find_checkup_centers_paged(
        PageQuery.model_validate({"page": 1, "size": 20}),
        hospital_category_id=category.id,
        is_operation=False,
        group_id=group.id,
    )

    assert [center.id for center in page.items] == [matched.id]
    # 응답에 쓰는 이름이 조인되어 있다.
    assert page.items[0].hospital_category.name == "종합병원"
    assert page.items[0].group is not None
    assert page.items[0].group.group_name == "KMI"


async def test_find_checkup_centers_paged_pages() -> None:
    repository = CheckupCenterRepository()
    for _ in range(3):
        await create_checkup_center()

    page = await repository.find_checkup_centers_paged(
        PageQuery.model_validate({"page": 2, "size": 2})
    )

    assert len(page.items) == 1
    assert (page.page, page.size, page.total, page.pages) == (2, 2, 3, 2)


async def test_get_checkup_center_by_code_returns_center_or_none() -> None:
    repository = CheckupCenterRepository()
    center = await create_checkup_center(code="H00007")

    found = await repository.get_checkup_center_by_code("H00007")
    missing = await repository.get_checkup_center_by_code("H99")

    assert found is not None
    assert found.id == center.id
    assert missing is None


async def test_get_checkup_center_joins_names_or_returns_none() -> None:
    repository = CheckupCenterRepository()
    center = await create_checkup_center(group=await create_center_group())

    found = await repository.get_checkup_center(center.id)
    missing = await repository.get_checkup_center(999_999)

    assert found is not None
    assert found.hospital_category.name == "종합병원"
    assert found.group is not None
    assert found.group.group_name == "KMI"
    assert missing is None


async def test_exists_checkup_center_code() -> None:
    repository = CheckupCenterRepository()
    await create_checkup_center(code="H00001")

    assert await repository.exists_checkup_center_code("H00001") is True
    assert await repository.exists_checkup_center_code("H00002") is False


async def test_get_hospital_category_by_code() -> None:
    repository = CheckupCenterRepository()
    category = await create_hospital_category(code="HC2")

    found = await repository.get_hospital_category_by_code("HC2")

    assert found is not None
    assert found.id == category.id
    assert await repository.get_hospital_category_by_code("HC99") is None


async def test_find_center_groups_orders_by_id() -> None:
    repository = CheckupCenterRepository()
    first = await create_center_group(group_name="하나로")
    second = await create_center_group(group_name="KMI")

    groups = await repository.find_center_groups()

    assert [group.id for group in groups] == [first.id, second.id]


async def test_create_checkup_center_saves_all_fields() -> None:
    repository = CheckupCenterRepository()
    category = await create_hospital_category()
    group = await create_center_group()

    center = await repository.create_checkup_center(
        CheckupCenterCreateData(
            code="H00012",
            name_kor="KMI 강남",
            hospital_category_id=category.id,
            tel="02-1234-5678",
            address_full="서울 강남구 테헤란로 1",
            group_id=group.id,
            is_operation=False,
        )
    )

    saved = await CheckupCenter.get(id=center.id)
    assert (saved.code, saved.name_kor, saved.tel, saved.address_full) == (
        "H00012",
        "KMI 강남",
        "02-1234-5678",
        "서울 강남구 테헤란로 1",
    )
    assert (saved.hospital_category_id, saved.group_id, saved.is_operation) == (
        category.id,
        group.id,
        False,
    )


async def test_update_checkup_center_saves_changes_only() -> None:
    repository = CheckupCenterRepository()
    center = await create_checkup_center(name_kor="KMI 강남", group=await create_center_group())
    loaded = await repository.get_checkup_center(center.id)
    assert loaded is not None

    await repository.update_checkup_center(loaded, {"name_kor": "KMI 강남센터", "group_id": None})

    saved = await CheckupCenter.get(id=center.id)
    assert (saved.name_kor, saved.group_id, saved.code) == ("KMI 강남센터", None, center.code)


async def test_exists_checkup_center_code_excludes_given_center() -> None:
    repository = CheckupCenterRepository()
    center = await create_checkup_center(code="H00012")

    assert await repository.exists_checkup_center_code("H00012") is True
    assert (
        await repository.exists_checkup_center_code("H00012", exclude_center_id=center.id) is False
    )


async def test_get_hospital_category_by_name_returns_match() -> None:
    repository = CheckupCenterRepository()
    category = await create_hospital_category(name="의원")

    found = await repository.get_hospital_category_by_name("의원")

    assert found is not None
    assert found.id == category.id
    assert await repository.get_hospital_category_by_name("없음") is None


async def test_get_or_create_center_group_new_name_creates() -> None:
    repository = CheckupCenterRepository()
    group, is_created = await repository.get_or_create_center_group("KMI")

    assert is_created is True
    assert await CenterGroup.filter(id=group.id, group_name="KMI").exists()


async def test_get_or_create_center_group_name_differs_in_case_returns_existing() -> None:
    repository = CheckupCenterRepository()
    existing = await create_center_group(group_name="KMI")

    group, is_created = await repository.get_or_create_center_group("kmi")

    assert (group.id, is_created) == (existing.id, False)


async def test_delete_checkup_center_removes_row() -> None:
    repository = CheckupCenterRepository()
    center = await create_checkup_center()

    await repository.delete_checkup_center(center)

    assert not await CheckupCenter.filter(id=center.id).exists()


async def test_find_operating_center_ids_in_group_returns_operating_group_centers() -> None:
    group = await create_center_group(group_name="KMI")
    other_group = await create_center_group(group_name="하나로")
    first = await create_checkup_center(group=group)
    await create_checkup_center(group=group, is_operation=False)
    third = await create_checkup_center(group=group)
    await create_checkup_center(group=other_group)
    await create_checkup_center()

    center_ids = await CheckupCenterRepository().find_operating_center_ids_in_group(group.id)

    assert center_ids == [first.id, third.id]


async def test_find_operating_center_ids_in_group_no_center_returns_empty() -> None:
    group = await create_center_group()

    center_ids = await CheckupCenterRepository().find_operating_center_ids_in_group(group.id)

    assert center_ids == []


async def test_find_centers_by_ids_orders_by_name_then_code() -> None:
    second = await create_checkup_center(code="H00012", name_kor="가나센터")
    first = await create_checkup_center(code="H00011", name_kor="가나센터")
    last = await create_checkup_center(code="H00010", name_kor="다라센터", is_operation=False)

    found = await CheckupCenterRepository().find_centers_by_ids(None)

    assert [center.id for center in found] == [first.id, second.id, last.id]


async def test_find_centers_by_ids_returns_only_given_ids() -> None:
    picked = await create_checkup_center()
    await create_checkup_center()

    found = await CheckupCenterRepository().find_centers_by_ids([picked.id])

    assert [center.id for center in found] == [picked.id]
