"""행이 잠겼는지 보는 통합 테스트 도구."""

import asyncio
from contextvars import Context

from tortoise.exceptions import OperationalError
from tortoise.models import Model

# MySQL 이 NOWAIT 로 잠긴 행을 만났을 때 내는 오류 번호
_LOCK_NOWAIT_ERROR = 3572


async def is_locked(model: type[Model], row_id: int, context: Context) -> bool:
    """다른 연결에서 기다리지 않고 잠가 본다. context 는 트랜잭션을 열기 전에 복사한 것이다."""

    async def lock() -> None:
        await model.select_for_update(nowait=True).get(id=row_id)

    try:
        await asyncio.create_task(lock(), context=context)
    except OperationalError as error:
        if str(_LOCK_NOWAIT_ERROR) not in str(error):
            raise
        return True
    return False
