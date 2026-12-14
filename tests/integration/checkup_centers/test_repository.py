"""센터 테이블 제약 통합 테스트 (실제 MySQL)."""

import pytest
from tortoise.exceptions import IntegrityError

from tests.factories.checkup_centers import (
    create_center_group,
    create_checkup_center,
    create_hospital_category,
)


async def test_create_center_duplicated_code_raises_integrity_error() -> None:
    await create_checkup_center(code="H00001")

    with pytest.raises(IntegrityError):
        await create_checkup_center(code="H00001")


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
