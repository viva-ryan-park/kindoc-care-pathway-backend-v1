"""유소견 판정 값 마이그레이션(0003) 통합 테스트."""

from collections.abc import Callable
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import SmallCheckup, SmallCheckupCriteria, SmallCheckupEvaluationRange

pytestmark = pytest.mark.usefixtures("base_data")


@pytest.fixture
def migration(load_migration: Callable[[str], Any]) -> Any:
    return load_migration("0003_fill_evaluation_values")


async def _ranges(code: str) -> list[tuple[Any, ...]]:
    rows = await SmallCheckupEvaluationRange.filter(
        small_checkup_criteria__small_checkup__code=code
    ).order_by("id")
    return [
        (
            row.evaluation_level.value,
            row.evaluation_male_min,
            row.evaluation_male_max,
            row.evaluation_female_min,
            row.evaluation_female_max,
            row.evaluation_keywords,
        )
        for row in rows
    ]


async def test_marks_and_names_every_evaluation_item(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    items = await SmallCheckup.filter(is_evaluation_use=True)
    assert len(items) == 119
    assert all(item.evaluation_name and item.evaluation_sub_group for item in items)
    assert await SmallCheckup.filter(evaluation_name__isnull=False).count() == 119
    item = await SmallCheckup.get(code="CH239")
    assert (item.evaluation_name, item.evaluation_sub_group) == ("수면위내시경", "내시경")


async def test_fills_group_display_in_order(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    rows = (
        await SmallCheckup.filter(evaluation_group_sort_order__isnull=False)
        .distinct()
        .order_by("evaluation_group_sort_order")
        .values_list(
            "evaluation_group_sort_order", "evaluation_group", "evaluation_group_display_name"
        )
    )
    assert rows == [
        (1, "내시경", "내시경"),
        (2, "CT", "CT"),
        (3, "폐결핵 및 기타 흉부질환", "폐/흉부"),
        (4, "MRI/MRA", "MRI/MRA"),
        (5, "골밀도 검사", "골밀도"),
        (6, "초음파", "초음파"),
        (7, "심전도", "심전도"),
        (8, "유방 Mammo", "유방"),
        (9, "비만", "비만"),
        (10, "고혈압", "고혈압"),
        (11, "당뇨병", "당뇨"),
        (12, "이상지질혈증", "이상지질"),
    ]
    assert await SmallCheckup.filter(evaluation_group_sort_order__isnull=False).count() == 119


async def test_item_that_is_not_evaluated_stays_empty(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    # CH310 은 묶음 이름이 있지만 판정 항목이 아니다
    item = await SmallCheckup.get(code="CH310")
    assert item.evaluation_group == "MRI/MRA"
    assert not item.is_evaluation_use
    assert item.evaluation_name is None
    assert item.evaluation_group_display_name is None


async def test_fills_ranges(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    assert await SmallCheckupEvaluationRange.all().count() == 59
    assert await _ranges("CH164") == [
        ("LOW", 0, 100, 0, 100, []),
        ("MEDIUM", 100, 126, 100, 126, []),
        ("HIGH", 126, None, 126, None, []),
    ]
    assert await _ranges("CH387") == [
        ("LOW", 0, 20, 0, 28, []),
        ("MEDIUM", 20, 25, 28, 30, []),
        ("HIGH", 25, None, 30, None, []),
    ]
    assert await _ranges("CH18") == [
        ("LOW", 90, 110, 90, 110, ["정상체중", "표준", "정상"]),
        ("MEDIUM", 110, 120, 110, 120, ["과체중", "저체중"]),
        ("HIGH", 120, None, 120, None, ["고도비만", "비만"]),
        ("MEDIUM", 0, 90, 0, 90, []),
    ]
    assert await _ranges("CH262") == [
        ("LOW", None, None, None, None, ["정상"]),
        ("MEDIUM", None, None, None, None, ["비활동성 폐결핵"]),
    ]
    assert await _ranges("CH230") == []


async def test_missing_item_stops(migration: Any) -> None:
    await SmallCheckup.filter(code="CH164").delete()

    with pytest.raises(RuntimeError, match="CH164"):
        await migration.fill(Tortoise.apps, None)

    assert not await SmallCheckup.exists(is_evaluation_use=True)


@pytest.mark.parametrize("evaluation_group", [None, "유방"])
async def test_unknown_group_stops(migration: Any, evaluation_group: str | None) -> None:
    await SmallCheckup.filter(code="CH255").update(evaluation_group=evaluation_group)

    with pytest.raises(RuntimeError, match="CH255"):
        await migration.fill(Tortoise.apps, None)

    assert not await SmallCheckup.exists(is_evaluation_use=True)


async def test_item_without_active_criteria_stops(migration: Any) -> None:
    await SmallCheckupCriteria.filter(small_checkup__code="CH33").update(is_active=False)

    with pytest.raises(RuntimeError, match="CH33"):
        await migration.fill(Tortoise.apps, None)


async def test_clear_restores_state(migration: Any) -> None:
    before = await SmallCheckup.all().order_by("id").values()
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    after = await SmallCheckup.all().order_by("id").values()
    assert after == before
    assert not await SmallCheckupEvaluationRange.exists()
