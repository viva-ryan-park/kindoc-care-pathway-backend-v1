"""추적관찰 보고서 발송 예약 취소 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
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
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import create_follow_up_report_send_schedule
from tests.logins import post_login

_URL = "/api/v1/follow-up-reports"
_OLD_EDITED_AT = datetime(2026, 12, 2, 1, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_result(
    center: CheckupCenter,
    *,
    send_state: SendState | None = SendState.WAIT,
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
        send_date=date(2099, 1, 1) if send_state else None,
        last_edited_at=_OLD_EDITED_AT,
    )
    return checkup_result, dispatch


async def _cancel(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Any:
    return await client.post(f"{_URL}/{checkup_result_id}/send-reservation/cancel", headers=headers)


async def test_cancel_send_sets_cancel_clears_date_and_logs(client: AsyncClient) -> None:
    writer = await create_account(account_role=AccountRole.ADMIN)
    canceller = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(await create_checkup_center(), writer=writer)

    response = await _cancel(client, await _headers(client, canceller), checkup_result.id)

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"id": checkup_result.id, "sendState": "CANCEL"}
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.send_state, saved.send_date, saved.account_id) == (
        SendState.CANCEL,
        None,
        canceller.id,
    )
    assert saved.last_edited_at > _OLD_EDITED_AT
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id)
    assert [(log.state_type, log.state, log.send_date, log.account_id) for log in logs] == [
        ("SEND", "CANCEL", None, canceller.id)
    ]


@pytest.mark.parametrize("send_state", [None, SendState.SUCCESS, SendState.FAIL, SendState.CANCEL])
async def test_cancel_send_not_reserved_returns_409(
    client: AsyncClient, send_state: SendState | None
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(), send_state=send_state
    )

    response = await _cancel(client, headers, checkup_result.id)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "FOLLOW_UP_SEND_NOT_RESERVED"
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state == send_state
    assert not await CheckupResultDispatchStateLog.exists()


async def test_cancel_send_hospital_user_own_center_cancels(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result, _ = await _given_result(own)

    response = await _cancel(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 200


async def test_cancel_send_out_of_scope_returns_403(client: AsyncClient) -> None:
    account = await create_account(
        account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )
    checkup_result, dispatch = await _given_result(await create_checkup_center())

    response = await _cancel(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state == SendState.WAIT


async def test_cancel_send_missing_result_returns_404(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await _cancel(client, headers, 999_999)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_cancel_send_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(f"{_URL}/1/send-reservation/cancel")

    assert response.status_code == 401


@pytest.mark.parametrize("status", [SendState.WAIT, SendState.FAIL_RETRY])
async def test_cancel_send_closes_latest_schedule_only(
    client: AsyncClient, status: SendState
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center(), send_state=status)
    # 앞서 넣지 못한 줄은 이력이라 그대로 둔다
    old = await create_follow_up_report_send_schedule(
        dispatch=dispatch, status=SendState.FAIL_RETRY, claimed_at=_OLD_EDITED_AT
    )
    latest = await create_follow_up_report_send_schedule(
        dispatch=dispatch,
        status=status,
        # 넣지 못한 줄에는 집은 시각이 남아 있어도 취소된다
        claimed_at=_OLD_EDITED_AT if status == SendState.FAIL_RETRY else None,
    )

    response = await _cancel(client, headers, checkup_result.id)

    assert response.status_code == 200, response.text
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state == SendState.CANCEL
    saved = await FollowUpReportSendSchedule.get(id=latest.id)
    assert saved.status == SendState.CANCEL
    assert saved.updated_at > latest.updated_at
    assert (await FollowUpReportSendSchedule.get(id=old.id)).status == SendState.FAIL_RETRY


async def test_cancel_send_already_processing_returns_409(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    schedule = await create_follow_up_report_send_schedule(
        dispatch=dispatch, claimed_at=_OLD_EDITED_AT
    )

    response = await _cancel(client, headers, checkup_result.id)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "FOLLOW_UP_SEND_ALREADY_PROCESSING"
    assert error["details"] == [{"checkupResultIds": [checkup_result.id]}]
    assert (await CheckupResultDispatch.get(id=dispatch.id)).send_state == SendState.WAIT
    assert (await FollowUpReportSendSchedule.get(id=schedule.id)).status == SendState.WAIT
