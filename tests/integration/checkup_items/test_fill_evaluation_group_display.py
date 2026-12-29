"""유소견 묶음의 화면 이름·순서 마이그레이션(0020) 통합 테스트."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import SmallCheckup
from tests.factories.checkup_items import create_small_checkup

_PATH = Path(__file__).parents[3] / "migrations" / "0020_fill_evaluation_group_display.py"


@pytest.fixture
def migration() -> Any:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location("fill_evaluation_group_display", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _displays() -> dict[str, tuple[str | None, int | None]]:
    return {
        small_checkup.code: (
            small_checkup.evaluation_group_display_name,
            small_checkup.evaluation_group_sort_order,
        )
        for small_checkup in await SmallCheckup.all()
    }


async def test_fills_every_group_in_display_order(migration: Any) -> None:
    expected = {
        "내시경": ("내시경", 1),
        "CT": ("CT", 2),
        "폐결핵 및 기타 흉부질환": ("폐/흉부", 3),
        "MRI/MRA": ("MRI/MRA", 4),
        "골밀도 검사": ("골밀도", 5),
        "초음파": ("초음파", 6),
        "심전도": ("심전도", 7),
        "유방 Mammo": ("유방", 8),
        "비만": ("비만", 9),
        "고혈압": ("고혈압", 10),
        "당뇨병": ("당뇨", 11),
        "이상지질혈증": ("이상지질", 12),
    }
    # 코드를 묶음 이름으로 바로 찾을 수 있게 순번을 붙인다
    codes = {f"CH{number}": group for number, group in enumerate(expected, start=9001)}
    for code, group in codes.items():
        await create_small_checkup(code=code, is_evaluation_use=True, evaluation_group=group)

    await migration.fill(Tortoise.apps, None)

    assert await _displays() == {code: expected[group] for code, group in codes.items()}


async def test_leaves_item_that_is_not_evaluated_empty(migration: Any) -> None:
    # CH310 은 묶음 이름이 있지만 판정 항목이 아니다
    await create_small_checkup(code="CH310", evaluation_group="MRI/MRA")
    await create_small_checkup(code="CH1")

    await migration.fill(Tortoise.apps, None)

    assert await _displays() == {"CH310": (None, None), "CH1": (None, None)}


@pytest.mark.parametrize("evaluation_group", [None, "유방"])
async def test_unknown_group_stops_migration(migration: Any, evaluation_group: str | None) -> None:
    await create_small_checkup(
        code="CH255", is_evaluation_use=True, evaluation_group=evaluation_group
    )

    with pytest.raises(RuntimeError, match="CH255"):
        await migration.fill(Tortoise.apps, None)


async def test_clear_empties_values(migration: Any) -> None:
    await create_small_checkup(code="CH255", is_evaluation_use=True, evaluation_group="유방 Mammo")
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    assert await _displays() == {"CH255": (None, None)}
