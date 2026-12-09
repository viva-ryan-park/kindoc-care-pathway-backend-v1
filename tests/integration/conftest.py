from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from tortoise.contrib.test import truncate_all_models


@pytest.fixture(autouse=True)
async def _clean_database(app: FastAPI) -> AsyncIterator[None]:
    """테스트가 끝날 때마다 모든 테이블을 비운다.

    다음 테스트가 앞 테스트의 데이터를 보지 않게 한다.
    """
    yield
    await truncate_all_models()
