"""기초 데이터 마이그레이션 테스트가 함께 쓰는 fixture."""

import importlib.util
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

_MIGRATIONS = Path(__file__).parents[3] / "migrations"


@pytest.fixture
def load_migration() -> Callable[[str], Any]:
    """마이그레이션 파일을 모듈로 읽는다. 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다."""

    def load(file_name: str) -> Any:
        spec = importlib.util.spec_from_file_location(file_name, _MIGRATIONS / f"{file_name}.py")
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return load


@pytest.fixture
async def base_data(load_migration: Callable[[str], Any]) -> None:
    """검사항목과 해석 기준을 마이그레이션 값 그대로 넣는다."""
    await load_migration("0002_fill_base_data").fill(Tortoise.apps, None)
