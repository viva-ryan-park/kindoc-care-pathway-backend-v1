"""검진 결과 수정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from pytest_mock import MockerFixture

from app.checkup_results.service import build_identity_key
from app.db.models import (
    Account,
    AuditLog,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
)
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    EvaluationState,
    ReservationType,
    SendState,
    SummaryKind,
)
from app.integrations.innerpink.client import InnerpinkClient
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria
from tests.integration.conftest import FakeInnerpink, miss_duplicate_lookup_once
from tests.logins import post_login

_URL = "/api/v1/checkup-results"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return await _headers(client, await create_account(account_role=AccountRole.ADMIN))


async def _hospital_headers(client: AsyncClient, center: CheckupCenter) -> dict[str, str]:
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    return await _headers(client, account)


def _body(center_code: str = "H00007", **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "targetName": "홍길동",
        "targetGender": 1,
        "targetBirthday": "1980-01-02",
        "targetPhone": "01012345678",
        "isThirdParty": True,
        "centerCode": center_code,
        "checkupType": "TOTAL",
        "checkupDate": "2026-12-01",
        "details": [{"smallCheckupCode": "CH131", "value": "35"}],
        "hospitalSummary": None,
    }
    body.update(fields)
    return body


async def _given_items() -> None:
    small_checkup = await create_small_checkup(
        code="CH131", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL
    )
    await create_small_checkup_criteria(small_checkup=small_checkup)
    await create_small_checkup(code="CH132", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL)
    await create_small_checkup(code="CH673")
    await create_small_checkup(code="CH232", is_active=False)


async def _registered(client: AsyncClient, headers: dict[str, str], **fields: Any) -> int:
    """등록 API 로 결과를 하나 만든다."""
    response = await client.post(_URL, json=_body(**fields), headers=headers)
    assert response.status_code == 201
    checkup_result_id: int = response.json()["data"]["id"]
    return checkup_result_id


async def _send_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    """추적관찰 보고서 발송 상태 이력 (상태, 바꾼 계정). 남긴 순서."""
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.SEND
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def _evaluation_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    """유소견 상태 이력 (상태, 바꾼 계정). 남긴 순서."""
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def test_update_checkup_result_changes_all_and_returns_200(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    other_center = await create_checkup_center(code="H00008")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    result_key = (await CheckupResult.get(id=checkup_result_id)).result_key
    editor = await create_account(account_role=AccountRole.ADMIN)
    body = _body(
        "H00008",
        targetName="김철수",
        targetGender=2,
        targetBirthday="1990-03-04",
        targetPhone="01099998888",
        checkupType="NATIONAL",
        checkupDate="2026-12-05",
        details=[{"smallCheckupCode": "CH132", "value": "10.5"}],
        hospitalSummary="재검 필요",
    )

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=body, headers=await _headers(client, editor)
    )

    assert response.status_code == 200
    # 저장한 뒤 큐 재등록을 보내 분류중이 된다
    assert response.json()["data"] == {"id": checkup_result_id}
    assert innerpink.paths() == ["/queue/enqueue", "/queue/re-enqueue"]
    checkup_result = await CheckupResult.get(id=checkup_result_id)
    # 검진 결과 키는 수정해도 바뀌지 않는다
    assert checkup_result.result_key == result_key
    assert checkup_result.target_name == "김철수"
    assert checkup_result.target_gender == 2
    assert checkup_result.target_birthday == date(1990, 3, 4)
    assert checkup_result.center_id == other_center.id
    assert checkup_result.checkup_type == CheckupType.NATIONAL
    # 2026-12-05 0시 KST
    assert checkup_result.checkup_date == datetime(2026, 12, 4, 15, tzinfo=UTC)
    # 같은 결과 판단 값은 고친 값으로 다시 만든다
    assert checkup_result.identity_key == build_identity_key(
        target_name="김철수",
        target_gender=2,
        target_birthday=date(1990, 3, 4),
        target_phone="01099998888",
        center_id=other_center.id,
        checkup_date=datetime(2026, 12, 4, 15, tzinfo=UTC),
    )
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert [(detail.value, detail.small_checkup_criteria_id) for detail in details] == [
        ("10.5", None)
    ]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    assert dispatch.account_id == editor.id
    assert dispatch.target_phone == "01099998888"
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING
    assert dispatch.evaluation_transaction_id == innerpink.body()["transaction_id"]
    # 수정은 발송 이력에 남기지 않는다. 등록할 때 남은 한 줄뿐이다
    assert [state for state, _ in await _send_logs(dispatch.id)] == ["AVAILABLE"]
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [(summary.summary, summary.status, summary.account_id) for summary in summaries] == [
        ("재검 필요", SummaryKind.HUMAN_PRIMARY, editor.id)
    ]
    audit_log = await AuditLog.get(action=AuditAction.CHECKUP_RESULT_UPDATED)
    assert audit_log.actor_account_id == editor.id
    assert audit_log.target_type == AuditTargetType.CHECKUP_RESULT
    assert audit_log.target_id == str(checkup_result_id)
    assert audit_log.after_value == {
        "changed_fields": [
            "target_name",
            "target_gender",
            "target_birthday",
            "target_phone",
            "center_id",
            "checkup_type",
            "checkup_date",
            "details",
            "hospital_summary",
        ],
        "source": "EDIT",
    }


async def test_update_checkup_result_same_values_records_no_changed_field(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 200
    audit_log = await AuditLog.get(action=AuditAction.CHECKUP_RESULT_UPDATED)
    assert audit_log.after_value == {"changed_fields": [], "source": "EDIT"}


async def test_update_checkup_result_value_only_records_details(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    body = _body(details=[{"smallCheckupCode": "CH131", "value": "60"}])

    await client.put(f"{_URL}/{checkup_result_id}", json=body, headers=headers)

    audit_log = await AuditLog.get(action=AuditAction.CHECKUP_RESULT_UPDATED)
    assert audit_log.after_value == {"changed_fields": ["details"], "source": "EDIT"}


async def _hospital_summaries(checkup_result_id: int) -> list[tuple[str, int | None]]:
    """쌓인 병원 소견 (글, 쓴 계정). 쌓인 순서."""
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    summaries = await CheckupResultSummary.filter(
        dispatch_id=dispatch.id, status=SummaryKind.HUMAN_PRIMARY
    ).order_by("id")
    return [(summary.summary, summary.account_id) for summary in summaries]


async def _changed_fields() -> list[str]:
    audit_log = await AuditLog.filter(action=AuditAction.CHECKUP_RESULT_UPDATED).first()
    assert audit_log is not None
    assert audit_log.after_value is not None
    changed_fields: list[str] = audit_log.after_value["changed_fields"]
    return changed_fields


async def test_update_checkup_result_same_hospital_summary_adds_nothing(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers, hospitalSummary="위염 의심")

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(hospitalSummary=" 위염 의심  "),
        headers=headers,
    )

    assert response.status_code == 200
    assert [text for text, _ in await _hospital_summaries(checkup_result_id)] == ["위염 의심"]
    assert await _changed_fields() == []


async def test_update_checkup_result_changed_hospital_summary_adds_row_with_editor(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers, hospitalSummary="위염 의심")
    editor = await create_account(account_role=AccountRole.ADMIN)

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(hospitalSummary="위염 의심, 3개월 뒤 재검"),
        headers=await _headers(client, editor),
    )

    assert response.status_code == 200
    saved = await _hospital_summaries(checkup_result_id)
    assert saved[1:] == [("위염 의심, 3개월 뒤 재검", editor.id)]
    assert saved[0][0] == "위염 의심"
    assert await _changed_fields() == ["hospital_summary"]


@pytest.mark.parametrize("cleared", [None, "", "  "])
async def test_update_checkup_result_cleared_hospital_summary_adds_empty_row(
    client: AsyncClient, cleared: str | None
) -> None:
    # 지우면 빈 글 한 줄을 쌓고 앞의 글은 남긴다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers, hospitalSummary="위염 의심")

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body(hospitalSummary=cleared), headers=headers
    )
    await register_access_reason(client, headers, checkup_result_id)
    detail = await client.get(f"{_URL}/{checkup_result_id}", headers=headers)

    assert response.status_code == 200
    assert [text for text, _ in await _hospital_summaries(checkup_result_id)] == [
        "위염 의심",
        "",
    ]
    assert await _changed_fields() == ["hospital_summary"]
    assert detail.json()["data"]["hospitalSummary"] is None


async def test_update_checkup_result_without_hospital_summary_field_returns_400(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    body = _body()
    del body["hospitalSummary"]

    response = await client.put(f"{_URL}/{checkup_result_id}", json=body, headers=headers)

    assert response.status_code == 400
    assert not await AuditLog.filter(action=AuditAction.CHECKUP_RESULT_UPDATED).exists()


async def test_update_checkup_result_ch673_is_saved_as_result_value(
    client: AsyncClient,
) -> None:
    # CH673 은 다른 검사와 같은 결과 값이다. 병원 소견과는 상관없다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    body = _body(
        details=[
            {"smallCheckupCode": "CH131", "value": "35"},
            {"smallCheckupCode": "CH673", "value": "위염 의심"},
        ],
    )

    response = await client.put(f"{_URL}/{checkup_result_id}", json=body, headers=headers)

    assert response.status_code == 200
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id).order_by("id")
    assert [detail.value for detail in details] == ["35", "위염 의심"]
    assert await _hospital_summaries(checkup_result_id) == []


@pytest.mark.parametrize(
    "evaluation_state",
    [EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT],
)
async def test_update_checkup_result_keeps_confirmed_evaluation(
    client: AsyncClient, innerpink: FakeInnerpink, evaluation_state: EvaluationState
) -> None:
    # 유소견 확정 뒤는 AI 요청으로 덮지 않는다. AI 서버에는 다시 보낸다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    first_transaction_id = dispatch.evaluation_transaction_id
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_state=evaluation_state)

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 200
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == evaluation_state
    assert dispatch.evaluation_transaction_id == first_transaction_id
    assert innerpink.paths()[-1] == "/queue/re-enqueue"
    # 등록 때 한 줄뿐이다
    assert await _evaluation_logs(dispatch.id) == [("AI_PROCESSING", None)]


@pytest.mark.parametrize("send_state", list(SendState))
async def test_update_checkup_result_any_send_state_saves_and_keeps_send(
    client: AsyncClient, send_state: SendState
) -> None:
    # 발송한 뒤에도 고칠 수 있다. 발송 상태·발송일은 그대로고 등록(수정)일시는 바뀐다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    old_edited_at = datetime(2026, 1, 1, tzinfo=UTC)
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result_id).update(
        send_state=send_state, send_date=date(2026, 12, 3), last_edited_at=old_edited_at
    )

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(details=[{"smallCheckupCode": "CH131", "value": "70"}]),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert [detail.value for detail in details] == ["70"]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    assert (dispatch.send_state, dispatch.send_date) == (send_state, date(2026, 12, 3))
    assert dispatch.last_edited_at > old_edited_at
    assert [state for state, _ in await _send_logs(dispatch.id)] == ["AVAILABLE"]


_NO_MARKS = (False, False)


async def _marks(checkup_result_id: int) -> tuple[bool, bool]:
    """(예약 후 결과 변경, 정정 발송 필요)"""
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    return dispatch.is_changed_after_reservation, dispatch.is_correction_send_required


async def _given_sent(
    checkup_result_id: int, send_state: SendState | None, *, was_sent: bool
) -> None:
    """발송 상태를 정하고, 발송성공한 적이 있으면 이력을 남긴다."""
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    await CheckupResultDispatch.filter(id=dispatch.id).update(send_state=send_state)
    if was_sent:
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch.id, state_type=DispatchStateType.SEND, state=SendState.SUCCESS
        )


@pytest.mark.parametrize(
    ("send_state", "was_sent", "expected"),
    [
        (None, False, _NO_MARKS),
        (SendState.WAIT, False, (True, False)),
        (SendState.FAIL, False, _NO_MARKS),
        (SendState.CANCEL, False, _NO_MARKS),
        (SendState.SUCCESS, True, (False, True)),
        # 발송성공 뒤 다시 예약하거나 취소했어도 수검자는 고치기 전 결과를 받았다
        (SendState.WAIT, True, (True, True)),
        (SendState.FAIL, True, (False, True)),
        (SendState.CANCEL, True, (False, True)),
    ],
)
async def test_update_checkup_result_changed_value_turns_on_marks(
    client: AsyncClient,
    send_state: SendState | None,
    was_sent: bool,
    expected: tuple[bool, bool],
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    await _given_sent(checkup_result_id, send_state, was_sent=was_sent)

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(details=[{"smallCheckupCode": "CH131", "value": "70"}]),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert await _marks(checkup_result_id) == expected


async def test_update_checkup_result_added_item_turns_on_marks(client: AsyncClient) -> None:
    # 있던 값은 그대로여도 항목이 늘면 바뀐 것이다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    await _given_sent(checkup_result_id, SendState.WAIT, was_sent=True)

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(
            details=[
                {"smallCheckupCode": "CH131", "value": "35"},
                {"smallCheckupCode": "CH132", "value": "10"},
            ]
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert await _marks(checkup_result_id) == (True, True)


async def test_update_checkup_result_same_values_keeps_marks_off(client: AsyncClient) -> None:
    # 이름과 병원 소견만 고치면 켜지 않는다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    await _given_sent(checkup_result_id, SendState.WAIT, was_sent=True)

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(targetName="김철수", hospitalSummary="재검 필요"),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert await _marks(checkup_result_id) == _NO_MARKS


_CHANGED_DETAILS = [{"smallCheckupCode": "CH131", "value": "70"}]


@pytest.mark.parametrize(
    ("evaluation_state", "fields", "expected"),
    [
        (EvaluationState.AI_CONFIRM, {"details": _CHANGED_DETAILS}, True),
        (EvaluationState.SENDING, {"details": _CHANGED_DETAILS}, True),
        # 모두 발송은 다시 보내야 하는 일이라 이 표시를 켜지 않는다
        (EvaluationState.ALL_SENT, {"details": _CHANGED_DETAILS}, False),
        # 확정 전이면 새 값으로 다시 판정한다
        (EvaluationState.AI_SUCCESS, {"details": _CHANGED_DETAILS}, False),
        # 검사값이 그대로면 켜지 않는다
        (EvaluationState.AI_CONFIRM, {"targetGender": 2, "hospitalSummary": "재검"}, False),
    ],
)
async def test_update_checkup_result_marks_changed_after_confirm(
    client: AsyncClient, evaluation_state: EvaluationState, fields: dict[str, Any], expected: bool
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    dispatches = CheckupResultDispatch.filter(checkup_result_id=checkup_result_id)
    await dispatches.update(evaluation_state=evaluation_state)

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body(**fields), headers=headers
    )

    assert response.status_code == 200, response.text
    dispatch = await dispatches.get()
    assert dispatch.is_changed_after_confirm is expected


@pytest.mark.parametrize(("value", "expected"), [("70", True), ("35", False)])
async def test_update_checkup_result_confirmed_while_sending_marks_changed_after_confirm(
    client: AsyncClient, mocker: MockerFixture, value: str, expected: bool
) -> None:
    # 고친 뒤 AI 서버에 보내는 사이에 고치기 전 판정을 확정했다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    dispatches = CheckupResultDispatch.filter(checkup_result_id=checkup_result_id)
    await dispatches.update(evaluation_state=EvaluationState.AI_SUCCESS)

    async def confirm(*_: Any) -> None:
        await dispatches.update(evaluation_state=EvaluationState.AI_CONFIRM)

    mocker.patch.object(InnerpinkClient, "re_enqueue", side_effect=confirm)

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body(details=[{"smallCheckupCode": "CH131", "value": value}]),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    dispatch = await dispatches.get()
    assert dispatch.evaluation_state == EvaluationState.AI_CONFIRM
    assert dispatch.is_changed_after_confirm is expected


async def test_update_checkup_result_reconfirmed_while_sending_keeps_mark_off(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    # 확정 뒤에 고친 것은 고칠 때 켰다. 보내는 사이에 다시 확정해 끈 표시를 다시 켜지 않는다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    dispatches = CheckupResultDispatch.filter(checkup_result_id=checkup_result_id)
    await dispatches.update(evaluation_state=EvaluationState.AI_CONFIRM)

    async def confirm(*_: Any) -> None:
        await dispatches.update(is_changed_after_confirm=False)

    mocker.patch.object(InnerpinkClient, "re_enqueue", side_effect=confirm)

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body(details=_CHANGED_DETAILS), headers=headers
    )

    assert response.status_code == 200, response.text
    dispatch = await dispatches.get()
    assert dispatch.is_changed_after_confirm is False


async def test_update_checkup_result_same_values_keeps_marks_on(client: AsyncClient) -> None:
    # 켜진 표시는 값이 그대로인 수정으로 꺼지지 않는다
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result_id).update(
        send_state=SendState.WAIT,
        is_changed_after_reservation=True,
        is_correction_send_required=True,
    )

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 200, response.text
    assert await _marks(checkup_result_id) == (True, True)


async def test_update_checkup_result_adoc_returns_422(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result_id).update(
        resv_type=ReservationType.ADOC
    )

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_EDITABLE"


async def test_update_checkup_result_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()

    response = await client.put(f"{_URL}/999999", json=_body(), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


async def test_update_checkup_result_same_as_other_result_returns_409_with_id(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    other_id = await _registered(client, headers)
    checkup_result_id = await _registered(client, headers, targetName="김철수")

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_DUPLICATED"
    assert response.json()["error"]["details"] == [{"checkupResultId": other_id}]


async def test_update_checkup_result_lookup_missed_returns_409_by_unique_key(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    other_id = await _registered(client, headers)
    checkup_result_id = await _registered(client, headers, targetName="김철수")
    miss_duplicate_lookup_once(mocker)

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_DUPLICATED"
    assert response.json()["error"]["details"] == [{"checkupResultId": other_id}]
    # 고친 내용은 모두 되돌린다
    assert (await CheckupResult.get(id=checkup_result_id)).target_name == "김철수"


async def test_update_checkup_result_hospital_user_out_of_scope_result_returns_403(
    client: AsyncClient,
) -> None:
    await create_checkup_center(code="H00007")
    own = await create_checkup_center(code="H00008")
    await _given_items()
    checkup_result_id = await _registered(client, await _admin_headers(client))

    response = await client.put(
        f"{_URL}/{checkup_result_id}",
        json=_body("H00008"),
        headers=await _hospital_headers(client, own),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert (await CheckupResult.get(id=checkup_result_id)).center_id != own.id


async def test_update_checkup_result_hospital_user_moves_to_out_of_scope_center_returns_403(
    client: AsyncClient,
) -> None:
    own = await create_checkup_center(code="H00007")
    await create_checkup_center(code="H00008")
    await _given_items()
    headers = await _hospital_headers(client, own)
    checkup_result_id = await _registered(client, headers)

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body("H00008"), headers=headers
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"


async def test_update_checkup_result_scope_center_group_moves_within_group_returns_200(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(
        code="H00007", group=group, access_scope=CenterAccessScope.CENTER_GROUP
    )
    group_center = await create_checkup_center(code="H00008", group=group)
    await _given_items()
    headers = await _hospital_headers(client, own)
    checkup_result_id = await _registered(client, headers)

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body("H00008"), headers=headers
    )

    assert response.status_code == 200
    assert (await CheckupResult.get(id=checkup_result_id)).center_id == group_center.id


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"isThirdParty": False}, "THIRD_PARTY_CONSENT_REQUIRED"),
        ({"details": [{"smallCheckupCode": "CH99999", "value": "1"}]}, "CHECKUP_CODE_UNKNOWN"),
        ({"details": [{"smallCheckupCode": "CH232", "value": "1"}]}, "CHECKUP_RESULT_NOT_ALLOWED"),
        (
            {"details": [{"smallCheckupCode": "CH131", "value": "abc"}]},
            "CHECKUP_RESULT_VALUE_INVALID",
        ),
    ],
)
async def test_update_checkup_result_registration_checks_return_422_and_save_nothing(
    client: AsyncClient, fields: dict[str, Any], code: str
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body(**fields), headers=headers
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    [detail] = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert detail.value == "35"


async def test_update_checkup_result_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.put(f"{_URL}/1", json=_body())

    assert response.status_code == 401


async def test_update_checkup_result_not_in_ai_server_enqueues(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    innerpink.status_codes["/queue/re-enqueue"] = 404

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    # AI 서버에 없으면 큐 등록으로 다시 보낸다
    assert response.status_code == 200
    assert innerpink.paths() == ["/queue/enqueue", "/queue/re-enqueue", "/queue/enqueue"]
    assert innerpink.body(1)["transaction_id"] == innerpink.body(2)["transaction_id"]
    assert innerpink.body(2)["transaction_id"].startswith("renq_")


async def test_update_checkup_result_ai_server_failure_returns_200_with_fail(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    innerpink.status_codes["/queue/re-enqueue"] = 503

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 200
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    assert dispatch.evaluation_state == EvaluationState.AI_FAILURE
