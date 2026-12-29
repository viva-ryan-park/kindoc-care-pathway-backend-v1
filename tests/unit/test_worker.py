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
from app.follow_up_reports.service import FollowUpSendService
from app.worker import (
    SendService,
    run_background_workers,
    run_send_worker,
    seconds_until_next_cycle,
)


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


async def test_run_send_worker_keeps_running_after_error(mocker: MockerFixture) -> None:
    service: AsyncMock = mocker.create_autospec(EvaluationSendService, instance=True)
    service.run_cycle.side_effect = [RuntimeError("예상 못 한 오류"), None]
    # 두 바퀴를 돌고 세 번째 바퀴 앞에서 멈춘다
    sleep = mocker.patch("app.worker.asyncio.sleep", side_effect=[None, asyncio.CancelledError()])

    with pytest.raises(asyncio.CancelledError):
        await run_send_worker("evaluation_send", service)

    assert service.run_cycle.await_count == 2
    assert all(0 < call.args[0] <= 600 for call in sleep.await_args_list)


async def test_run_background_workers_runs_both_and_stops_on_exit(
    mocker: MockerFixture, make_worker_settings: Callable[[str | None], Settings]
) -> None:
    events: list[str] = []
    services: dict[str, SendService] = {}

    async def _worker(name: str, service: SendService) -> None:
        events.append("started")
        services[name] = service
        try:
            await asyncio.Event().wait()
        finally:
            events.append("stopped")

    mocker.patch.object(worker, "run_send_worker", _worker)

    async with run_background_workers(make_worker_settings("mysql://user@msghub.invalid/msg_hub")):
        await asyncio.sleep(0)
        assert events == ["started"] * 2

    assert events == ["started"] * 2 + ["stopped"] * 2
    assert isinstance(services["evaluation_send"], EvaluationSendService)
    follow_up = services["follow_up_send"]
    assert isinstance(follow_up, FollowUpSendService)
    assert (follow_up.environment, follow_up.send_time) == ("test", time(14, 0))


async def test_run_background_workers_slow_worker_does_not_block_other(
    mocker: MockerFixture, make_worker_settings: Callable[[str | None], Settings]
) -> None:
    async def _stuck(_service: EvaluationSendService, _now: datetime) -> None:
        await asyncio.Event().wait()

    mocker.patch.object(EvaluationSendService, "run_cycle", _stuck)
    run_cycle = mocker.patch.object(FollowUpSendService, "run_cycle")

    async with run_background_workers(make_worker_settings("mysql://user@msghub.invalid/msg_hub")):
        await asyncio.sleep(0)

    run_cycle.assert_awaited_once()


async def test_run_background_workers_without_msghub_does_not_start(
    mocker: MockerFixture, make_worker_settings: Callable[[str | None], Settings]
) -> None:
    run = mocker.patch.object(worker, "run_send_worker")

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
