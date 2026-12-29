"""신체 부위와 검사항목 분류 마이그레이션(0014) 통합 테스트."""

import importlib.util
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from loguru import logger
from tortoise import Tortoise

from app.db.models import BodyPart, SmallCheckup
from tests.factories.checkup_items import create_middle_checkup, create_small_checkup

_PATH = Path(__file__).parents[3] / "migrations" / "0014_fill_body_parts.py"


@pytest.fixture
def migration() -> Any:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location("fill_body_parts", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def log_lines() -> Iterator[list[str]]:
    lines: list[str] = []
    handler_id = logger.add(lines.append, format="{message}")
    yield lines
    logger.remove(handler_id)


async def _create_items(codes: list[str]) -> None:
    middle_checkup = await create_middle_checkup()
    for code in codes:
        await create_small_checkup(code=code, middle_checkup=middle_checkup)


async def _body_part_codes() -> dict[str, str | None]:
    rows = await SmallCheckup.all().values_list("code", "body_part__code")
    return {str(code): body_part_code for code, body_part_code in rows}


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


async def test_links_items_and_leaves_unclassified_item_empty(
    migration: Any, log_lines: list[str]
) -> None:
    # CH8 시력(좌안), CH1 성별. 나머지 코드는 DB 에 없어도 넘어간다
    await _create_items(["CH8", "CH1", "CH99999"])

    await migration.fill(Tortoise.apps, None)

    assert await _body_part_codes() == {"CH8": "face_brain", "CH1": "etc_blood", "CH99999": None}
    # DB 에 없는 코드는 부위마다 한 줄로 알린다
    missing = [line for line in log_lines if line.startswith("body_part_checkups_missing")]
    assert len(missing) == 10
    assert missing[0].split() == [
        "body_part_checkups_missing",
        "face_brain:",
        *(code for code in migration.CHECKUP_CODES["face_brain"] if code != "CH8"),
    ]


async def test_database_without_items_gets_body_parts_only(
    migration: Any, log_lines: list[str]
) -> None:
    await migration.fill(Tortoise.apps, None)

    assert await BodyPart.all().count() == 10
    assert log_lines == []


async def test_clear_removes_links_and_body_parts(migration: Any) -> None:
    await _create_items(["CH8"])
    await migration.fill(Tortoise.apps, None)

    await migration.clear(Tortoise.apps, None)

    assert await _body_part_codes() == {"CH8": None}
    assert await BodyPart.all().count() == 0
