"""유소견 기본 안내 문구와 추적 주기 마이그레이션(0024) 통합 테스트."""

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import EvaluationCycle, EvaluationDefaultText, EvaluationDefaultTextVersion
from app.enums.checkup_results import EvaluationLevel
from tests.factories.checkup_items import create_middle_checkup, create_small_checkup

_MIGRATIONS = Path(__file__).parents[3] / "migrations"

# 원본 엑셀에서 계산한 해시. (검사, 등급, 쓸 문구), (검사, 등급, 주기, 먼저 보내는 일수)
_GUIDES_SHA256 = (
    "fd153951d7ed73bf142481127976ddcfb24da0d0992d167ccc15acafde780128"  # pragma: allowlist secret
)
_CYCLES_SHA256 = (
    "2ca6b656df1d789ad3e95c49d3230d3023f92ff7630c8d920585aacce0bcf6e9"  # pragma: allowlist secret
)
# 해시를 계산한 원본은 등급을 숫자로 적는다
_LEVEL_NUMBERS = {EvaluationLevel.LOW: 1, EvaluationLevel.MEDIUM: 2, EvaluationLevel.HIGH: 3}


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
    return _load("0024_fill_evaluation_default_texts_and_cycles")


@pytest.fixture
def evaluation_codes() -> list[str]:
    """판정 항목으로 표시한 119개 (0006)."""
    codes: list[str] = _load("0006_fill_evaluation_ranges").EVALUATION_CODES
    return codes


async def _create_evaluation_items(codes: list[str]) -> None:
    middle_checkup = await create_middle_checkup()
    for code in codes:
        await create_small_checkup(code=code, middle_checkup=middle_checkup, is_evaluation_use=True)


def _digest(rows: list[tuple[Any, ...]]) -> str:
    raw = json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


async def test_filled_values_match_original(migration: Any, evaluation_codes: list[str]) -> None:
    await _create_evaluation_items(evaluation_codes)

    await migration.fill(Tortoise.apps, None)

    version = await EvaluationDefaultTextVersion.get()
    assert (version.version, version.published_at is not None) == (1, True)
    texts = {
        (code, _LEVEL_NUMBERS[level]): text
        for code, level, text in await EvaluationDefaultText.filter(version=version).values_list(
            "small_checkup__code", "level", "text"
        )
    }
    # 겹친 줄이 있으면 앞에서 하나로 합쳐져 수가 달라진다
    assert await EvaluationDefaultText.all().count() == len(texts) == 145
    cycles = [
        (code, _LEVEL_NUMBERS[level], cycle_months, lead_days)
        for code, level, cycle_months, lead_days in await EvaluationCycle.all().values_list(
            "small_checkup__code", "level", "cycle_months", "lead_days"
        )
    ]
    assert len(cycles) == 357
    assert _digest(cycles) == _CYCLES_SHA256
    guides = [
        (code, level, texts.get((code, level), texts[None, level])) for code, level, _, _ in cycles
    ]
    assert _digest(guides) == _GUIDES_SHA256


async def test_database_without_items_is_left_empty(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    assert not await EvaluationDefaultTextVersion.exists()


async def test_mismatched_evaluation_items_stop_migration(
    migration: Any, evaluation_codes: list[str]
) -> None:
    missing, *rest = evaluation_codes
    await _create_evaluation_items([*rest, "CH99999"])

    with pytest.raises(RuntimeError, match=rf"{missing}, CH99999"):
        await migration.fill(Tortoise.apps, None)

    assert not await EvaluationDefaultTextVersion.exists()


async def test_clear_empties_tables(migration: Any, evaluation_codes: list[str]) -> None:
    await _create_evaluation_items(evaluation_codes)
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    for model in (EvaluationDefaultTextVersion, EvaluationDefaultText, EvaluationCycle):
        assert not await model.exists()
