"""종합소견 확정·확정 취소 API 통합 테스트 — HTTP 요청부터 DB 까지."""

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
    CheckupResultSummary,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import CheckupType, SendState, SummaryKind, SummaryState
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.logins import post_login

_URL = "/api/v1/checkup-results"
_OLD_EDITED_AT = datetime(2026, 12, 2, 1, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_result(
    center: CheckupCenter,
    *,
    writer: Account | None = None,
    send_state: SendState | None = None,
    summary_state: SummaryState = SummaryState.AI_SUMMARY_SUCCESS,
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
        target_phone="01012345678",
        resv_type="WALK_IN",
        summary_state=summary_state,
        summary_edited_at=_OLD_EDITED_AT,
        send_state=send_state,
        send_date=date(2026, 12, 20) if send_state else None,
        send_edited_at=_OLD_EDITED_AT if send_state else None,
    )
    return checkup_result, dispatch


async def _confirm(
    client: AsyncClient, headers: dict[str, str], checkup_result_id: int, body: Any
) -> Any:
    return await client.post(f"{_URL}/{checkup_result_id}/summary", json=body, headers=headers)


async def test_confirm_summary_saves_row_state_editor_and_log(client: AsyncClient) -> None:
    writer = await create_account(account_role=AccountRole.ADMIN)
    confirmer = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(await create_checkup_center(), writer=writer)

    response = await _confirm(
        client,
        await _headers(client, confirmer),
        checkup_result.id,
        {"summary": "  위염 의심, 3개월 뒤 재검 "},
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "id": checkup_result.id,
        "summaryState": "SUMMARY_CONFIRM",
    }
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [(item.summary, item.status, item.account_id) for item in summaries] == [
        ("위염 의심, 3개월 뒤 재검", SummaryKind.HUMAN_CONFIRMED, confirmer.id)
    ]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.SUMMARY_CONFIRM
    assert saved.account_id == confirmer.id
    assert saved.summary_edited_at is not None
    assert saved.summary_edited_at > _OLD_EDITED_AT
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id)
    assert [(log.state_type, log.state, log.account_id) for log in logs] == [
        ("SUMMARY", "SUMMARY_CONFIRM", confirmer.id)
    ]


async def test_confirm_summary_again_adds_another_row(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center())

    await _confirm(client, headers, checkup_result.id, {"summary": "위염 의심"})
    response = await _confirm(client, headers, checkup_result.id, {"summary": "위염"})

    assert response.status_code == 200
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id).order_by("id")
    assert [item.summary for item in summaries] == ["위염 의심", "위염"]
    assert await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id).count() == 2


@pytest.mark.parametrize("body", [{"summary": "   "}, {"summary": ""}, {}, {"summary": None}])
async def test_confirm_summary_blank_returns_400(client: AsyncClient, body: Any) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center())

    response = await _confirm(client, headers, checkup_result.id, body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await CheckupResultSummary.filter(dispatch_id=dispatch.id).exists()


async def test_confirm_summary_with_send_state_returns_409(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(), send_state=SendState.WAIT
    )

    response = await _confirm(client, headers, checkup_result.id, {"summary": "위염 의심"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_LOCKED"
    assert response.json()["error"]["details"] == [{"checkupResultId": checkup_result.id}]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.AI_SUMMARY_SUCCESS
    assert not await CheckupResultSummary.filter(dispatch_id=dispatch.id).exists()
    assert not await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch.id).exists()


async def test_confirm_summary_missing_result_returns_404(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await _confirm(client, headers, 999_999, {"summary": "위염 의심"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_confirm_summary_hospital_user_same_group_confirms(client: AsyncClient) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    sibling = await create_checkup_center(group=group)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result, _ = await _given_result(sibling)

    response = await _confirm(
        client, await _headers(client, account), checkup_result.id, {"summary": "위염 의심"}
    )

    assert response.status_code == 200


async def test_confirm_summary_hospital_user_out_of_scope_returns_403(
    client: AsyncClient,
) -> None:
    own = await create_checkup_center()
    other = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result, dispatch = await _given_result(other)

    response = await _confirm(
        client, await _headers(client, account), checkup_result.id, {"summary": "위염 의심"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert not await CheckupResultSummary.filter(dispatch_id=dispatch.id).exists()


async def test_confirm_summary_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(f"{_URL}/1/summary", json={"summary": "위염 의심"})

    assert response.status_code == 401


async def _cancel(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Any:
    return await client.post(f"{_URL}/{checkup_result_id}/summary/cancel", headers=headers)


async def _logs(dispatch_id: int) -> list[tuple[str, str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch_id).order_by("id")
    return [(log.state_type, log.state, log.account_id) for log in logs]


async def test_cancel_summary_confirm_returns_to_state_before_confirm(
    client: AsyncClient,
) -> None:
    confirmer = await create_account(account_role=AccountRole.ADMIN)
    canceller = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    for state in (SummaryState.REGISTERED, SummaryState.AI_SUMMARY_SUCCESS):
        await CheckupResultDispatchStateLog.create(
            dispatch=dispatch, state_type="SUMMARY", state=state
        )
    confirm_headers = await _headers(client, confirmer)
    # 두 번 확정해도 확정 앞의 상태로 돌아간다
    await _confirm(client, confirm_headers, checkup_result.id, {"summary": "위염 의심"})
    await _confirm(client, confirm_headers, checkup_result.id, {"summary": "위염"})

    response = await _cancel(client, await _headers(client, canceller), checkup_result.id)

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "id": checkup_result.id,
        "summaryState": "AI_SUMMARY_SUCCESS",
    }
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.AI_SUMMARY_SUCCESS
    assert saved.account_id == confirmer.id
    assert saved.send_state is None
    assert saved.send_edited_at is None
    assert (await _logs(dispatch.id))[-1] == ("SUMMARY", "AI_SUMMARY_SUCCESS", canceller.id)
    assert len(await _logs(dispatch.id)) == 5
    # 종합소견 줄은 그대로 둔다 (2026-12-18 결정)
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id).order_by("id")
    assert [item.summary for item in summaries] == ["위염 의심", "위염"]


async def test_cancel_summary_confirm_then_confirm_again_returns_same_state(
    client: AsyncClient,
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(await create_checkup_center())
    await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type="SUMMARY", state=SummaryState.AI_SUMMARY_FAIL
    )
    await _confirm(client, headers, checkup_result.id, {"summary": "위염 의심"})
    await _cancel(client, headers, checkup_result.id)
    await _confirm(client, headers, checkup_result.id, {"summary": "위염"})

    response = await _cancel(client, headers, checkup_result.id)

    assert response.json()["data"]["summaryState"] == "AI_SUMMARY_FAIL"


async def test_cancel_summary_confirm_without_log_returns_registered(
    client: AsyncClient,
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(), summary_state=SummaryState.SUMMARY_CONFIRM
    )

    response = await _cancel(client, headers, checkup_result.id)

    assert response.json()["data"]["summaryState"] == "REGISTERED"
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.REGISTERED
    assert saved.summary_edited_at is not None
    assert saved.summary_edited_at > _OLD_EDITED_AT


@pytest.mark.parametrize("send_state", list(SendState))
async def test_cancel_summary_confirm_clears_send_state_and_logs_cancel(
    client: AsyncClient, send_state: SendState
) -> None:
    # 발송 상태가 무엇이든 비운다. 정정 발송 길을 열어 둔다 (2026-12-18 결정)
    account = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(),
        summary_state=SummaryState.SUMMARY_CONFIRM,
        send_state=send_state,
    )

    response = await _cancel(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 200
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.send_state is None
    assert saved.send_date is None
    assert saved.send_edited_at is not None
    assert saved.send_edited_at > _OLD_EDITED_AT
    assert await _logs(dispatch.id) == [
        ("SEND", "CANCEL", account.id),
        ("SUMMARY", "REGISTERED", account.id),
    ]


async def test_cancel_summary_confirm_not_confirmed_returns_409(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(), send_state=SendState.WAIT
    )

    response = await _cancel(client, headers, checkup_result.id)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SUMMARY_NOT_CONFIRMED"
    assert response.json()["error"]["details"] == [{"checkupResultId": checkup_result.id}]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.summary_state, saved.send_state) == (
        SummaryState.AI_SUMMARY_SUCCESS,
        SendState.WAIT,
    )
    assert await _logs(dispatch.id) == []


async def test_cancel_summary_confirm_missing_result_returns_404(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await _cancel(client, headers, 999_999)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_cancel_summary_confirm_out_of_scope_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result, dispatch = await _given_result(
        await create_checkup_center(), summary_state=SummaryState.SUMMARY_CONFIRM
    )

    response = await _cancel(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.summary_state == SummaryState.SUMMARY_CONFIRM


async def test_cancel_summary_confirm_own_center_user_cancels(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    checkup_result, _ = await _given_result(own, summary_state=SummaryState.SUMMARY_CONFIRM)

    response = await _cancel(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 200
