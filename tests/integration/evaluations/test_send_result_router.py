"""유소견 목록·상세를 볼 때 메시지허브 발송 결과를 맞추는 통합 테스트 — HTTP 요청부터 DB 까지.

메시지허브 표는 같은 테스트 DB 에 있다. 월별 로그 테이블은 UMS_MSG 와 같은 모양으로 만들고 지운다.
"""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pypika_tortoise.dialects import MySQLQuery
from pypika_tortoise.queries import Table
from pypika_tortoise.terms import Parameter

from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
)
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result_dispatch
from tests.logins import post_login

_TODAY = datetime.now(KST).date()
_YESTERDAY = _TODAY - timedelta(days=1)
_LOG_TABLE = f"UMS_LOG_{_YESTERDAY:%Y%m}"


@pytest.fixture
async def log_table() -> AsyncIterator[str]:
    """어제가 든 달의 로그 테이블. 에이전트가 결과 받은 줄을 옮기는 곳이다."""
    db = UmsMsg._meta.db
    await db.execute_script(f"CREATE TABLE `{_LOG_TABLE}` LIKE `UMS_MSG`")
    yield _LOG_TABLE
    await db.execute_script(f"DROP TABLE `{_LOG_TABLE}`")


async def _headers(client: AsyncClient) -> dict[str, str]:
    account: Account = await create_account(account_role=AccountRole.ADMIN)
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given(
    items: int = 1, send_date: date = _YESTERDAY
) -> tuple[CheckupResultDispatch, list[CheckupResultEvaluationSendSchedule]]:
    """발송 중인 결과와 항목마다 예약 중인 줄."""
    dispatch = await create_checkup_result_dispatch()
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=EvaluationState.SENDING
    )
    schedules = []
    for _ in range(items):
        evaluation = await CheckupResultEvaluation.create(
            dispatch=dispatch,
            small_checkup=await create_small_checkup(),
            level=EvaluationLevel.HIGH,
        )
        schedules.append(
            await CheckupResultEvaluationSendSchedule.create(
                dispatch=dispatch,
                small_checkup_id=evaluation.small_checkup_id,
                send_date=send_date,
                status=EvaluationSendStatus.RESERVED,
            )
        )
    return dispatch, schedules


def _row(
    schedule: CheckupResultEvaluationSendSchedule, status: str, code: str | None
) -> dict[str, Any]:
    return {
        "client_key": f"evs-test-{schedule.id}",
        "traffic_type": "normal",
        "msg_status": status,
        "req_date": datetime.combine(schedule.send_date, datetime.min.time(), tzinfo=UTC),
        "template_code": "EVAL_SEND",
        "done_code": code,
    }


async def _log(table: str, schedule: CheckupResultEvaluationSendSchedule, code: str) -> None:
    """로그 테이블로 옮겨진 줄 하나."""
    log = Table(table)
    columns = ("CLIENT_KEY", "TRAFFIC_TYPE", "MSG_STATUS", "REQ_DATE", "TEMPLATE_CODE", "DONE_CODE")
    sql = MySQLQuery.into(log).columns(*columns).insert(*[Parameter("%s")] * len(columns)).get_sql()
    await UmsMsg._meta.db.execute_query(
        sql,
        [
            f"evs-test-{schedule.id}",
            "normal",
            "complete",
            datetime.combine(schedule.send_date, datetime.min.time()),
            "EVAL_SEND",
            code,
        ],
    )


async def _statuses(dispatch: CheckupResultDispatch) -> list[EvaluationSendStatus]:
    rows = await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id).order_by("id")
    return [row.status for row in rows]


async def _detail(client: AsyncClient, dispatch: CheckupResultDispatch) -> dict[str, Any]:
    headers = await _headers(client)
    await register_access_reason(client, headers, dispatch.checkup_result_id)
    response = await client.get(
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluations", headers=headers
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def test_detail_marks_success_from_log_and_moves_to_all_sent(
    client: AsyncClient, log_table: str
) -> None:
    dispatch, (schedule,) = await _given()
    await _log(log_table, schedule, "10000")

    data = await _detail(client, dispatch)

    assert data["items"][0]["sendInfo"]["state"] == "SUCCESS"
    assert data["evaluationState"] == "ALL_SENT"
    assert await _statuses(dispatch) == [EvaluationSendStatus.SUCCESS]
    # 결과 반영은 시스템이 바꾼 것이고, 유소견 수정 시각은 채우지 않는다
    log = await CheckupResultDispatchStateLog.get(
        dispatch_id=dispatch.id, state_type=DispatchStateType.EVALUATION
    )
    assert (log.state, log.account_id) == (EvaluationState.ALL_SENT, None)
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_edited_at is None


async def test_detail_marks_fail_for_other_code(client: AsyncClient, log_table: str) -> None:
    dispatch, (schedule,) = await _given()
    await _log(log_table, schedule, "32120")

    data = await _detail(client, dispatch)

    assert data["items"][0]["sendInfo"]["state"] == "FAIL"
    assert data["evaluationState"] == "SENDING"
    assert await _statuses(dispatch) == [EvaluationSendStatus.FAIL]


async def test_detail_reads_complete_row_not_moved_yet(client: AsyncClient) -> None:
    # 로그 테이블로 옮기기 전의 complete 줄도 결과다
    dispatch, (schedule,) = await _given()
    await UmsMsg.create(**_row(schedule, "complete", "10000"))

    await _detail(client, dispatch)

    assert await _statuses(dispatch) == [EvaluationSendStatus.SUCCESS]


async def test_detail_keeps_reserved_without_result(client: AsyncClient, log_table: str) -> None:
    # 보냈지만 결과가 아직 없는 줄, 메시지허브에 아예 없는 줄은 예약으로 둔다
    dispatch, (sent, missing) = await _given(items=2)
    await UmsMsg.create(**_row(sent, "request", None))

    data = await _detail(client, dispatch)

    assert [item["sendInfo"]["state"] for item in data["items"]] == ["RESERVED", "RESERVED"]
    assert await _statuses(dispatch) == [EvaluationSendStatus.RESERVED] * 2
    assert missing.id != sent.id


async def test_detail_skips_schedule_before_send_time(client: AsyncClient) -> None:
    # 발송 시각 전인 줄은 메시지허브를 보지 않는다
    dispatch, (schedule,) = await _given(send_date=_TODAY + timedelta(days=1))
    await UmsMsg.create(**_row(schedule, "complete", "10000"))

    await _detail(client, dispatch)

    assert await _statuses(dispatch) == [EvaluationSendStatus.RESERVED]


async def test_detail_skips_result_without_consent(client: AsyncClient) -> None:
    dispatch, (schedule,) = await _given()
    await CheckupResultDispatch.filter(id=dispatch.id).update(is_third_party=False)
    await UmsMsg.create(**_row(schedule, "complete", "10000"))

    await _detail(client, dispatch)

    assert await _statuses(dispatch) == [EvaluationSendStatus.RESERVED]


async def test_list_shows_synced_state(client: AsyncClient, log_table: str) -> None:
    dispatch, (schedule,) = await _given()
    await _log(log_table, schedule, "10000")

    response = await client.get("/api/v1/evaluations", headers=await _headers(client))

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    (item,) = [item for item in data["items"] if item["id"] == dispatch.checkup_result_id]
    assert item["evaluationState"] == "ALL_SENT"
    assert data["evaluationStateCounts"]["ALL_SENT"] == 1
    assert await _statuses(dispatch) == [EvaluationSendStatus.SUCCESS]
