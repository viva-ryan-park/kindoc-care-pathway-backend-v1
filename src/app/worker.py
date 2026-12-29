"""API 서버 안에서 정해진 간격으로 도는 작업 (ADR 0023).

규칙은 도메인 service 에 두고, 여기서는 언제 부를지만 정한다. gunicorn 워커와 서버마다 하나씩
돌므로, 부르는 작업은 여럿이 함께 돌아도 한 번만 처리해야 한다.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Protocol

from loguru import logger

from app.core.config import Settings
from app.evaluations.dependencies import build_evaluation_send_service
from app.follow_up_reports.dependencies import build_follow_up_send_service
from app.lib.send_times import SEND_CYCLE_INTERVAL


class SendService(Protocol):
    """발송 작업 하나. 도메인마다 있다."""

    async def run_cycle(self, now: datetime) -> None: ...


@asynccontextmanager
async def run_background_workers(settings: Settings) -> AsyncIterator[None]:
    """앱이 떠 있는 동안 작업을 돌린다. DB 연결 풀이 열려 있는 안쪽에서 쓴다.

    작업마다 따로 돌려 한쪽이 느려도 다른 쪽 발송이 늦어지지 않는다.
    메시지허브 접속 정보가 없으면(로컬) 보낼 곳이 없어 돌리지 않는다.
    """
    if settings.msghub_database_url is None:
        yield
        return
    services: dict[str, SendService] = {
        "evaluation_send": build_evaluation_send_service(settings),
        "follow_up_send": build_follow_up_send_service(settings),
    }
    tasks = [
        asyncio.create_task(run_send_worker(name, service)) for name, service in services.items()
    ]
    try:
        yield
    finally:
        # 넣다가 멈춘 예약은 다음 바퀴에 들어갔는지 확인한다
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task


async def run_send_worker(name: str, service: SendService) -> None:
    """발송 작업을 뜨자마자 한 번, 그 뒤 10분 눈금마다 돌린다. 끝나지 않는다.

    name 은 로그 이름의 앞부분이다.
    """
    while True:
        started_at = datetime.now(UTC)
        try:
            await service.run_cycle(started_at)
        except Exception:
            logger.opt(exception=True).error(f"{name}_cycle_failed")
        finished_at = datetime.now(UTC)
        logger.info(
            f"{name}_cycle_finished",
            duration_ms=round((finished_at - started_at).total_seconds() * 1000),
        )
        await asyncio.sleep(seconds_until_next_cycle(finished_at))


def seconds_until_next_cycle(now: datetime) -> float:
    """다음 10분 눈금(00·10·20분…)까지 남은 초.

    끝난 때부터 10분을 세면 조금씩 밀려 넣는 시각(정각부터 10분 안)을 놓칠 수 있어 시계에 맞춘다.
    """
    interval = SEND_CYCLE_INTERVAL.total_seconds()
    return interval - now.timestamp() % interval
