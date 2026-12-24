"""판정 항목 표시와 판정 범위 값 마이그레이션(0006) 통합 테스트."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import SmallCheckup, SmallCheckupCriteria, SmallCheckupEvaluationRange
from tests.factories.checkup_items import (
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)

_PATH = Path(__file__).parents[3] / "migrations" / "0006_fill_evaluation_ranges.py"


@pytest.fixture
def migration() -> Any:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location("fill_evaluation_ranges", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _create_items(codes: list[str]) -> None:
    middle_checkup = await create_middle_checkup()
    for code in codes:
        small_checkup = await create_small_checkup(code=code, middle_checkup=middle_checkup)
        await create_small_checkup_criteria(small_checkup=small_checkup)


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


async def test_marks_items_and_fills_ranges(migration: Any) -> None:
    await _create_items([*migration.EVALUATION_CODES, "CH99999"])
    # 예전 해석 기준에는 범위를 넣지 않는다
    old = await create_small_checkup_criteria(
        small_checkup=await SmallCheckup.get(code="CH131"), is_active=False
    )

    await migration.fill(Tortoise.apps, None)

    assert await SmallCheckup.filter(is_evaluation_use=True).count() == 119
    assert not (await SmallCheckup.get(code="CH99999")).is_evaluation_use
    assert not await SmallCheckupEvaluationRange.exists(small_checkup_criteria_id=old.id)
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


async def test_empty_database_is_skipped(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    assert not await SmallCheckupEvaluationRange.exists()


async def test_missing_item_stops(migration: Any) -> None:
    await _create_items([code for code in migration.EVALUATION_CODES if code != "CH164"])

    with pytest.raises(RuntimeError, match="CH164"):
        await migration.fill(Tortoise.apps, None)

    assert not await SmallCheckup.exists(is_evaluation_use=True)


async def test_item_without_active_criteria_stops(migration: Any) -> None:
    await _create_items(migration.EVALUATION_CODES)
    await SmallCheckupCriteria.filter(small_checkup__code="CH33").update(is_active=False)

    with pytest.raises(RuntimeError, match="CH33"):
        await migration.fill(Tortoise.apps, None)


async def test_clear_restores_state(migration: Any) -> None:
    await _create_items(migration.EVALUATION_CODES)
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    assert not await SmallCheckup.exists(is_evaluation_use=True)
    assert not await SmallCheckupEvaluationRange.exists()
