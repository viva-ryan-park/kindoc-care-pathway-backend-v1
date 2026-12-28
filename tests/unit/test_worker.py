"""발송 작업을 언제 부르고 언제 멈추는지 (DB 없음)."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, time
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app import worker
from app.core.config import Settings
from app.evaluations.service import EvaluationSendService
from app.worker import run_background_workers, run_evaluation_send_worker, seconds_until_next_cycle


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 12, 24, 5, 0, 0, tzinfo=UTC), 600),
        (datetime(2026, 12, 24, 5, 3, 20, tzinfo=UTC), 400),
        (datetime(2026, 12, 24, 5, 9, 59, tzinfo=UTC), 1),
    ],
)
def test_seconds_until_next_cycle_follows_ten_minute_marks(now: datetime, expected: float) -> None:
    assert seconds_until_next_cycle(now) == expected


async def test_run_evaluation_send_worker_keeps_running_after_error(mocker: MockerFixture) -> None:
    service: AsyncMock = mocker.create_autospec(EvaluationSendService, instance=True)
    service.run_cycle.side_effect = [RuntimeError("예상 못 한 오류"), None]
    # 두 바퀴를 돌고 세 번째 바퀴 앞에서 멈춘다
    sleep = mocker.patch("app.worker.asyncio.sleep", side_effect=[None, asyncio.CancelledError()])

    with pytest.raises(asyncio.CancelledError):
        await run_evaluation_send_worker(service)

    assert service.run_cycle.await_count == 2
    assert all(0 < call.args[0] <= 600 for call in sleep.await_args_list)


async def test_run_background_workers_stops_worker_on_exit(
    mocker: MockerFixture, make_worker_settings: Callable[[str | None], Settings]
) -> None:
    events: list[str] = []

    async def _worker(_service: EvaluationSendService) -> None:
        events.append("started")
        try:
            await asyncio.Event().wait()
        finally:
            events.append("stopped")

    mocker.patch.object(worker, "run_evaluation_send_worker", _worker)

    async with run_background_workers(make_worker_settings("mysql://user@msghub.invalid/msg_hub")):
        await asyncio.sleep(0)
        assert events == ["started"]

    assert events == ["started", "stopped"]


async def test_run_background_workers_without_msghub_does_not_start(
    mocker: MockerFixture, make_worker_settings: Callable[[str | None], Settings]
) -> None:
    run = mocker.patch.object(worker, "run_evaluation_send_worker")

    async with run_background_workers(make_worker_settings(None)):
        await asyncio.sleep(0)

    run.assert_not_called()


@pytest.fixture
def make_worker_settings(mocker: MockerFixture) -> Callable[[str | None], Settings]:
    def _make(msghub_database_url: str | None) -> Settings:
        settings: Settings = mocker.Mock(
            spec=Settings,
            msghub_database_url=msghub_database_url,
            environment="test",
            adoc_web_url="https://adoc.test",
            evaluation_alimtalk_send_time=time(14, 0),
        )
        return settings

    return _make
