"""신체 부위와 검사항목 연결 마이그레이션(0004) 통합 테스트."""

from collections.abc import Callable
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import BodyPart, SmallCheckup

pytestmark = pytest.mark.usefixtures("base_data")


@pytest.fixture
def migration(load_migration: Callable[[str], Any]) -> Any:
    return load_migration("0004_fill_body_parts")


def test_each_checkup_code_belongs_to_one_body_part(migration: Any) -> None:
    codes = [code for codes in migration.CHECKUP_CODES.values() for code in codes]

    assert len(codes) == len(set(codes)) == 713
    assert list(migration.CHECKUP_CODES) == [code for code, _ in migration.BODY_PARTS]


async def test_fills_body_parts_in_display_order(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    rows = await BodyPart.all().order_by("sort_order").values_list("sort_order", "code", "name")
    assert rows == [
        (1, "face_brain", "얼굴·뇌"),
        (2, "thyroid", "갑상선"),
        (3, "lung", "폐"),
        (4, "heart_vessel", "심장·혈관"),
        (5, "breast", "유방"),
        (6, "liver_pancreas", "간·췌장"),
        (7, "kidney", "신장"),
        (8, "stomach_colon", "위·대장"),
        (9, "bone_joint", "뼈·관절"),
        (10, "etc_blood", "기타·혈액"),
    ]


async def test_links_every_classified_item(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    rows = await SmallCheckup.all().values_list("code", "body_part__code")
    linked = {code: body_part_code for code, body_part_code in rows if body_part_code}
    assert linked == {
        code: body_part_code
        for body_part_code, codes in migration.CHECKUP_CODES.items()
        for code in codes
    }


async def test_missing_item_stops(migration: Any) -> None:
    await SmallCheckup.filter(code="CH8").delete()

    with pytest.raises(RuntimeError, match="CH8"):
        await migration.fill(Tortoise.apps, None)

    assert not await BodyPart.exists()


async def test_clear_removes_links_and_body_parts(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    assert not await SmallCheckup.exists(body_part_id__isnull=False)
    assert not await BodyPart.exists()
