"""판정용 이름·판정 중분류·판정 분류·단위 값 마이그레이션(0018) 통합 테스트."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import SmallCheckup
from tests.factories.checkup_items import create_middle_checkup, create_small_checkup

_MIGRATIONS = Path(__file__).parents[3] / "migrations"


def _load(file_name: str) -> Any:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location(file_name, _MIGRATIONS / f"{file_name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migration() -> Any:
    return _load("0018_fill_evaluation_names")


@pytest.fixture
def evaluation_codes() -> list[str]:
    """판정 항목으로 표시한 119개 (0006)."""
    codes: list[str] = _load("0006_fill_evaluation_ranges").EVALUATION_CODES
    return codes


async def _create_items(codes: list[str]) -> None:
    middle_checkup = await create_middle_checkup()
    for code in codes:
        await create_small_checkup(
            code=code, name=f"화면 이름 {code}", middle_checkup=middle_checkup
        )


async def _values(code: str) -> tuple[str | None, str | None, str | None, str]:
    small_checkup = await SmallCheckup.get(code=code)
    return (
        small_checkup.evaluation_name,
        small_checkup.evaluation_group,
        small_checkup.evaluation_sub_group,
        small_checkup.unit,
    )


async def test_fills_every_evaluation_item(migration: Any, evaluation_codes: list[str]) -> None:
    await _create_items([*evaluation_codes, "CH99999"])
    await SmallCheckup.filter(code="CH164").update(evaluation_group="당뇨병", unit="mg/dL")

    await migration.fill(Tortoise.apps, None)

    filled = await SmallCheckup.filter(
        evaluation_name__isnull=False, evaluation_sub_group__isnull=False
    )
    assert {small_checkup.code for small_checkup in filled} == set(evaluation_codes)
    assert await _values("CH239") == ("수면위내시경", None, "내시경", "")
    assert await _values("CH18") == ("비만도", "비만", "비만도", "%")
    assert (await _values("CH385"))[3] == "kg/m2"
    # 이미 있던 판정 분류와 단위는 그대로 둔다
    assert (await _values("CH164"))[1::2] == ("당뇨병", "mg/dL")
    assert await _values("CH99999") == (None, None, None, "")
    # 화면과 보고서에 보이는 이름은 그대로 둔다
    assert (await SmallCheckup.get(code="CH239")).name == "화면 이름 CH239"


async def test_fills_empty_groups(migration: Any, evaluation_codes: list[str]) -> None:
    await _create_items(evaluation_codes)

    await migration.fill(Tortoise.apps, None)

    groups: dict[str, set[str]] = {}
    for small_checkup in await SmallCheckup.filter(evaluation_group__isnull=False):
        groups.setdefault(str(small_checkup.evaluation_group), set()).add(small_checkup.code)
    assert groups == {
        "MRI/MRA": {"CH313", "CH314", "CH316", "CH317", "CH318"},
        "골밀도 검사": {"CH150"},
        "폐결핵 및 기타 흉부질환": {"CH61"},
        "유방 Mammo": {"CH264"},
        "당뇨병": {"CH161"},
        "비만": {"CH18", "CH387", "CH712"},
    }


async def test_empty_database_is_skipped(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    assert not await SmallCheckup.exists()


async def test_missing_item_stops(migration: Any, evaluation_codes: list[str]) -> None:
    await _create_items([code for code in evaluation_codes if code != "CH164"])

    with pytest.raises(RuntimeError, match="CH164"):
        await migration.fill(Tortoise.apps, None)

    assert not await SmallCheckup.exists(evaluation_name__isnull=False)


async def test_clear_restores_state(migration: Any, evaluation_codes: list[str]) -> None:
    await _create_items(evaluation_codes)
    await SmallCheckup.filter(code="CH164").update(evaluation_group="당뇨병", unit="mg/dL")
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    assert await _values("CH164") == (None, "당뇨병", None, "mg/dL")
    assert await _values("CH18") == (None, None, None, "")
    assert await _values("CH385") == (None, None, None, "")
