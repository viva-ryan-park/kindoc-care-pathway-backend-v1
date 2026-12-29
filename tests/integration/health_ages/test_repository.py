"""HealthAgeRepository 통합 테스트 — 실제 MySQL 에서 쿼리를 본다.

건강나이를 받아 저장하는 흐름은 test_health_ages.py 가 본다.
"""

from contextvars import copy_context

from tortoise.transactions import in_transaction

from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupResultDispatch
from app.health_ages.repository import HealthAgeRepository
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)
from tests.locks import is_locked

_repository = HealthAgeRepository()


async def test_find_details_returns_saved_order_of_that_result() -> None:
    checkup_result = await create_checkup_result()
    first = await create_checkup_result_detail(checkup_result=checkup_result)
    second = await create_checkup_result_detail(checkup_result=checkup_result)
    await create_checkup_result_detail()

    details = await _repository.find_details(checkup_result.id)

    assert [detail.id for detail in details] == [first.id, second.id]


async def test_lock_dispatch_locks_only_that_result() -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    context = copy_context()

    async with in_transaction(DEFAULT_CONNECTION):
        await _repository.lock_dispatch(dispatch.checkup_result_id)

        assert await is_locked(CheckupResultDispatch, dispatch.id, context)
        assert not await is_locked(CheckupResultDispatch, other.id, context)
