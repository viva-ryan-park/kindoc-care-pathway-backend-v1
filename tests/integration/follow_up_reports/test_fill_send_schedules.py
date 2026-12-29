"""이미 발송예약인 건의 예약 줄을 만드는 마이그레이션(0016) 통합 테스트."""

import importlib.util
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tortoise import Tortoise

from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    FollowUpReportSendSchedule,
)
from app.enums.checkup_results import DispatchStateType, SendState
from tests.factories.accounts import create_account
from tests.factories.checkup_results import create_checkup_result_dispatch

pytestmark = pytest.mark.usefixtures("app")

_PATH = Path(__file__).parents[3] / "migrations" / "0016_fill_follow_up_report_send_schedules.py"
_SEND_DATE = date(2099, 1, 5)


@pytest.fixture
def fill_sql() -> str:
    # 파일 이름이 숫자로 시작해 import 문으로 읽을 수 없다
    spec = importlib.util.spec_from_file_location("fill_send_schedules", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module.FILL_SQL)


async def _given_dispatch(send_state: SendState | None) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        send_state=send_state, send_date=_SEND_DATE if send_state else None
    )
    return dispatch


async def test_fills_one_schedule_for_each_reserved_dispatch(fill_sql: str) -> None:
    reserved = await _given_dispatch(SendState.WAIT)
    # 이력이 없으면 예약한 사람을 모른다
    without_log = await _given_dispatch(SendState.WAIT)
    for send_state in (None, SendState.SUCCESS, SendState.FAIL, SendState.CANCEL):
        await _given_dispatch(send_state)
    first, last, other = [await create_account() for _ in range(3)]
    for account, state_type, state in (
        (first, DispatchStateType.SEND, "WAIT"),
        (last, DispatchStateType.SEND, "WAIT"),
        (other, DispatchStateType.EVALUATION, "AI_CONFIRM"),
    ):
        await CheckupResultDispatchStateLog.create(
            dispatch=reserved, account=account, state_type=state_type, state=state
        )

    # 두 번 돌려도 한 줄씩이다
    for _ in range(2):
        await Tortoise.get_connection(DEFAULT_CONNECTION).execute_script(fill_sql)

    schedules = await FollowUpReportSendSchedule.all().order_by("dispatch_id")
    assert [
        (row.dispatch_id, row.account_id, row.send_date, row.status, row.claimed_at)
        for row in schedules
    ] == [
        (reserved.id, last.id, _SEND_DATE, SendState.WAIT, None),
        (without_log.id, None, _SEND_DATE, SendState.WAIT, None),
    ]
