"""유소견 기본 안내 문구와 추적 주기 마이그레이션(0005) 통합 테스트."""

import hashlib
import json
from collections.abc import Callable
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.models import (
    EvaluationCycle,
    EvaluationDefaultText,
    EvaluationDefaultTextVersion,
    SmallCheckup,
)
from app.enums.checkup_results import EvaluationLevel

# 원본 엑셀에서 계산한 해시. (검사, 등급, 쓸 문구), (검사, 등급, 주기, 먼저 보내는 일수)
_GUIDES_SHA256 = (
    "fd153951d7ed73bf142481127976ddcfb24da0d0992d167ccc15acafde780128"  # pragma: allowlist secret
)
_CYCLES_SHA256 = (
    "2ca6b656df1d789ad3e95c49d3230d3023f92ff7630c8d920585aacce0bcf6e9"  # pragma: allowlist secret
)
# 해시를 계산한 원본은 등급을 숫자로 적는다
_LEVEL_NUMBERS = {EvaluationLevel.LOW: 1, EvaluationLevel.MEDIUM: 2, EvaluationLevel.HIGH: 3}


@pytest.fixture
def migration(load_migration: Callable[[str], Any]) -> Any:
    return load_migration("0005_fill_evaluation_default_texts_and_cycles")


@pytest.fixture(autouse=True)
async def evaluation_items(base_data: None, load_migration: Callable[[str], Any]) -> None:
    """판정 항목 119개를 표시한다."""
    await load_migration("0003_fill_evaluation_values").fill(Tortoise.apps, None)


def _digest(rows: list[tuple[Any, ...]]) -> str:
    raw = json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


async def test_filled_values_match_original(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    version = await EvaluationDefaultTextVersion.get()
    assert (version.version, version.description) == (1, "초기 값")
    assert version.published_at is not None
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


async def test_mismatched_evaluation_items_stop_migration(migration: Any) -> None:
    await SmallCheckup.filter(code="CH230").update(is_evaluation_use=False)
    await SmallCheckup.filter(code="CH1").update(is_evaluation_use=True)

    with pytest.raises(RuntimeError, match="CH1, CH230"):
        await migration.fill(Tortoise.apps, None)

    assert not await EvaluationDefaultTextVersion.exists()


async def test_database_without_evaluation_items_stops_migration(migration: Any) -> None:
    await SmallCheckup.all().update(is_evaluation_use=False)

    with pytest.raises(RuntimeError, match="CH230"):
        await migration.fill(Tortoise.apps, None)


async def test_clear_empties_tables(migration: Any) -> None:
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    for model in (EvaluationDefaultTextVersion, EvaluationDefaultText, EvaluationCycle):
        assert not await model.exists()
