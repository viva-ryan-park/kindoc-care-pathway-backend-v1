"""추적관찰 보고서 발송 예약 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.db.models import (
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    FollowUpReportSendSchedule,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import CheckupType, SendState
from app.lib.timezones import KST
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import create_follow_up_report_send_schedule
from tests.logins import post_login

_URL = "/api/v1/follow-up-reports/send-reservations"
_OLD_EDITED_AT = datetime(2026, 12, 2, 1, tzinfo=UTC)


def _tomorrow() -> date:
    return datetime.now(KST).date() + timedelta(days=1)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_result(
    center: CheckupCenter,
    *,
    send_state: SendState | None = None,
    writer: Account | None = None,
) -> tuple[CheckupResult, CheckupResultDispatch]:
    checkup_result = await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        center=center,
        checkup_type=CheckupType.TOTAL,
        checkup_date=datetime(2026, 11, 30, 15, tzinfo=UTC),
    )
    dispatch = await CheckupResultDispatch.create(
        checkup_result=checkup_result,
        account=writer,
        resv_type="WALK_IN",
        target_phone="01012345678",
        send_state=send_state,
        send_date=date(2026, 12, 3) if send_state else None,
        last_edited_at=_OLD_EDITED_AT,
    )
    return checkup_result, dispatch


async def _reserve(client: AsyncClient, headers: dict[str, str], body: Any) -> Any:
    return await client.post(_URL, json=body, headers=headers)


async def _schedules(dispatch: CheckupResultDispatch) -> list[tuple[date, SendState]]:
    """만든 순서대로 발송일과 상태."""
    rows = await FollowUpReportSendSchedule.filter(dispatch_id=dispatch.id).order_by("id")
    return [(row.send_date, row.status) for row in rows]


async def test_reserve_send_sets_wait_date_editor_and_logs(client: AsyncClient) -> None:
    writer = await create_account(account_role=AccountRole.ADMIN)
    reserver = await create_account(account_role=AccountRole.ADMIN)
    center = await create_checkup_center()
    first, first_dispatch = await _given_result(center, writer=writer)
    second, second_dispatch = await _given_result(center, writer=writer)
    send_date = _tomorrow()

    response = await _reserve(
        client,
        await _headers(client, reserver),
        {
            "checkupResultIds": [second.id, first.id, second.id],
            "sendDate": send_date.isoformat(),
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "checkupResultIds": [second.id, first.id],
        "sendDate": send_date.isoformat(),
    }
    for dispatch in (first_dispatch, second_dispatch):
        saved = await CheckupResultDispatch.get(id=dispatch.id)
        assert (saved.send_state, saved.send_date, saved.account_id) == (
            SendState.WAIT,
            send_date,
            reserver.id,
        )
        assert saved.last_edited_at > _OLD_EDITED_AT
        logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id)
        assert [(log.state_type, log.state, log.send_date, log.account_id) for log in logs] == [
            ("SEND", "WAIT", send_date, reserver.id)
        ]
        # 발송 작업이 찾는 예약 줄
        assert await _schedules(dispatch) == [(send_date, SendState.WAIT)]
        schedule = await FollowUpReportSendSchedule.get(dispatch_id=dispatch.id)
        assert (schedule.account_id, schedule.claimed_at) == (reserver.id, None)


@pytest.mark.parametrize("send_state", list(SendState))
async def test_reserve_send_any_send_state_reserves_again(
    client: AsyncClient, send_state: SendState
) -> None:
    # 발송성공 뒤 다시 예약도 된다
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(), send_state=send_state
    )

    response = await _reserve(
        client,
        headers,
        {"checkupResultIds": [checkup_result.id], "sendDate": _tomorrow().isoformat()},
    )

    assert response.status_code == 200
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.send_state, saved.send_date) == (SendState.WAIT, _tomorrow())


async def test_reserve_send_missing_result_returns_404_with_ids(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center())

    response = await _reserve(
        client,
        headers,
        {
            "checkupResultIds": [checkup_result.id, 999_999],
            "sendDate": _tomorrow().isoformat(),
        },
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert response.json()["error"]["details"] == [{"checkupResultIds": [999_999]}]
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state is None


async def test_reserve_send_out_of_scope_returns_403_with_ids(client: AsyncClient) -> None:
    own = await create_checkup_center()
    other = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    mine, _ = await _given_result(own)
    theirs, _ = await _given_result(other)

    response = await _reserve(
        client,
        await _headers(client, account),
        {"checkupResultIds": [mine.id, theirs.id], "sendDate": _tomorrow().isoformat()},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert response.json()["error"]["details"] == [{"checkupResultIds": [theirs.id]}]
    assert not await CheckupResultDispatchStateLog.exists()


async def test_reserve_send_hospital_user_own_center_reserves(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result, _ = await _given_result(own)

    response = await _reserve(
        client,
        await _headers(client, account),
        {"checkupResultIds": [checkup_result.id], "sendDate": _tomorrow().isoformat()},
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"checkupResultIds": [], "sendDate": "2099-01-01"},
        {"checkupResultIds": [1]},
        {"sendDate": "2099-01-01"},
        {"checkupResultIds": [1], "sendDate": "2099/01/01"},
    ],
)
async def test_reserve_send_bad_body_returns_400(client: AsyncClient, body: Any) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await _reserve(client, headers, body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("days", [0, -1])
async def test_reserve_send_today_or_past_returns_400(client: AsyncClient, days: int) -> None:
    # 발송일은 내일(KST)부터
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    send_date = datetime.now(KST).date() + timedelta(days=days)

    response = await _reserve(
        client,
        headers,
        {"checkupResultIds": [checkup_result.id], "sendDate": send_date.isoformat()},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state is None


async def test_reserve_send_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(
        _URL, json={"checkupResultIds": [1], "sendDate": _tomorrow().isoformat()}
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("status", "old_status"),
    [
        # 예약 중인 줄은 취소로 닫는다
        (SendState.WAIT, SendState.CANCEL),
        # 끝난 줄과 다시 시도할 실패 줄은 이력으로 둔다
        (SendState.SUCCESS, SendState.SUCCESS),
        (SendState.FAIL, SendState.FAIL),
        (SendState.FAIL_RETRY, SendState.FAIL_RETRY),
        (SendState.CANCEL, SendState.CANCEL),
    ],
)
async def test_reserve_send_again_adds_schedule(
    client: AsyncClient, status: SendState, old_status: SendState
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center(), send_state=status)
    old = await create_follow_up_report_send_schedule(
        dispatch=dispatch,
        status=status,
        # 넣고 끝난 줄에는 집은 시각이 남아 있다
        claimed_at=None if status == SendState.WAIT else _OLD_EDITED_AT,
    )

    response = await _reserve(
        client,
        headers,
        {"checkupResultIds": [checkup_result.id], "sendDate": _tomorrow().isoformat()},
    )

    assert response.status_code == 200, response.text
    assert await _schedules(dispatch) == [
        (old.send_date, old_status),
        (_tomorrow(), SendState.WAIT),
    ]


async def test_reserve_send_already_processing_returns_409_and_changes_nothing(
    client: AsyncClient,
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    center = await create_checkup_center()
    waiting, waiting_dispatch = await _given_result(center, send_state=SendState.WAIT)
    sending, sending_dispatch = await _given_result(center, send_state=SendState.WAIT)
    await create_follow_up_report_send_schedule(dispatch=waiting_dispatch)
    await create_follow_up_report_send_schedule(
        dispatch=sending_dispatch, claimed_at=_OLD_EDITED_AT
    )

    response = await _reserve(
        client,
        headers,
        {"checkupResultIds": [waiting.id, sending.id], "sendDate": _tomorrow().isoformat()},
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "FOLLOW_UP_SEND_ALREADY_PROCESSING"
    assert error["details"] == [{"checkupResultIds": [sending.id]}]
    for dispatch in (waiting_dispatch, sending_dispatch):
        assert await _schedules(dispatch) == [(date(2099, 1, 1), SendState.WAIT)]
        assert (await CheckupResultDispatch.get(id=dispatch.id)).send_date == dispatch.send_date
    assert not await CheckupResultDispatchStateLog.exists()
