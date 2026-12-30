"""기초 데이터 마이그레이션(0002) 통합 테스트."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import (
    HospitalCategory,
    LargeCheckup,
    MiddleCheckup,
    SmallCheckup,
    SmallCheckupCriteria,
)

_PATH = Path(__file__).parents[3] / "migrations" / "0002_fill_base_data.py"
_MODELS = (HospitalCategory, LargeCheckup, MiddleCheckup, SmallCheckup, SmallCheckupCriteria)


@pytest.fixture
def migration() -> Any:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location("fill_base_data", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _counts() -> list[int]:
    return [await model.all().count() for model in _MODELS]


async def test_fills_empty_database(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    assert await _counts() == [15, 35, 158, 757, 757]


async def test_names_have_no_surrounding_spaces(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    for model in (HospitalCategory, LargeCheckup, MiddleCheckup, SmallCheckup):
        names = [str(name) for name in await model.all().values_list("name", flat=True)]
        assert names == [name.strip() for name in names]


async def test_hospital_categories_keep_their_ids(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    rows = await HospitalCategory.all().order_by("id").values_list("id", "code", "name")
    assert rows[:4] == [
        (1, "HC1", "상급병원"),
        (2, "HC2", "종합병원"),
        (3, "HC3", "병원"),
        (4, "HC4", "의원"),
    ]
    assert [row[0] for row in rows] == list(range(1, 16))


async def test_checkup_items_are_linked_by_code(migration: Any) -> None:
    # 번호가 1 부터 시작하지 않아도 코드로 바르게 잇는다
    await LargeCheckup.create(code="CA999", name="먼저 있던 대분류")

    await migration.fill(Tortoise.apps, None)

    hdl = await SmallCheckup.get(code="CH131").select_related("large_checkup", "middle_checkup")
    row = next(row for row in migration.read_rows("small_checkups") if row["code"] == "CH131")
    assert hdl.large_checkup.code == row["large_checkup_code"]
    assert hdl.middle_checkup.code == row["middle_checkup_code"]
    criteria = await SmallCheckupCriteria.get(small_checkup_id=hdl.id)
    assert (criteria.male_min, criteria.male_max) == (40, None)
    assert (criteria.female_min, criteria.female_max) == (40, None)


async def test_every_checkup_item_has_one_active_criteria(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    criteria_ids = await SmallCheckupCriteria.filter(is_active=True).values_list(
        "small_checkup_id", flat=True
    )
    small_checkup_ids = await SmallCheckup.all().values_list("id", flat=True)
    assert sorted(criteria_ids) == sorted(small_checkup_ids)


async def test_clear_removes_everything(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    assert await _counts() == [0, 0, 0, 0, 0]
