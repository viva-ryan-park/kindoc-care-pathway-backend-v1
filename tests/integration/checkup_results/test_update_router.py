"""검진 결과 수정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient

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
    ReservationType,
    SendState,
    SummaryKind,
    SummaryState,
)
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria

_URL = "/api/v1/checkup-results"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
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


async def _state_logs(dispatch_id: int) -> list[tuple[str, str, int | None]]:
    """종합소견 상태 이력 (구분, 상태, 바꾼 계정). 남긴 순서."""
    logs = await CheckupResultDispatchStateLog.filter(dispatch_id=dispatch_id).order_by("id")
    return [(log.state_type, log.state, log.account_id) for log in logs]


async def test_update_checkup_result_changes_all_and_returns_200(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    other_center = await create_checkup_center(code="H00008")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    editor = await create_account(account_role=AccountRole.ADMIN)
    body = _body(
        "H00008",
        targetName="김철수",
        targetGender=2,
        targetBirthday="1990-03-04",
        targetPhone="01099998888",
        checkupType="NATIONAL",
        checkupDate="2026-12-05",
        details=[
            {"smallCheckupCode": "CH132", "value": "10.5"},
            {"smallCheckupCode": "CH673", "value": "재검 필요"},
        ],
    )

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=body, headers=await _headers(client, editor)
    )

    assert response.status_code == 200
    assert response.json()["data"] == {"id": checkup_result_id, "summaryState": "REGISTERED"}
    checkup_result = await CheckupResult.get(id=checkup_result_id)
    assert checkup_result.target_name == "김철수"
    assert checkup_result.target_gender == 2
    assert checkup_result.target_birthday == date(1990, 3, 4)
    assert checkup_result.center_id == other_center.id
    assert checkup_result.checkup_type == CheckupType.NATIONAL
    # 2026-12-05 0시 KST
    assert checkup_result.checkup_date == datetime(2026, 12, 4, 15, tzinfo=UTC)
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert [(detail.value, detail.small_checkup_criteria_id) for detail in details] == [
        ("10.5", None)
    ]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    assert dispatch.account_id == editor.id
    assert dispatch.target_phone == "01099998888"
    assert dispatch.summary_state == SummaryState.REGISTERED
    # 등록 한 줄, 수정 한 줄
    state_logs = await _state_logs(dispatch.id)
    assert len(state_logs) == 2
    assert state_logs[-1] == ("SUMMARY", "REGISTERED", editor.id)
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [(summary.summary, summary.status) for summary in summaries] == [
        ("재검 필요", SummaryKind.HUMAN_PRIMARY)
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
            "summary",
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


async def test_update_checkup_result_ai_summary_returns_to_registered(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    dispatch.summary_state = SummaryState.AI_SUMMARY_SUCCESS
    await dispatch.save()

    response = await client.put(f"{_URL}/{checkup_result_id}", json=_body(), headers=headers)

    assert response.status_code == 200
    await dispatch.refresh_from_db()
    assert dispatch.summary_state == SummaryState.REGISTERED
    assert [state for _, state, _ in await _state_logs(dispatch.id)] == [
        "REGISTERED",
        "REGISTERED",
    ]


async def test_update_checkup_result_confirmed_returns_409_and_saves_nothing(
    client: AsyncClient,
) -> None:
    # 소견을 확정했으면 확정을 취소한 뒤 고친다 (2026-12-17 결정, 기존과 다름).
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    dispatch.summary_state = SummaryState.SUMMARY_CONFIRM
    await dispatch.save()

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body(targetName="김철수"), headers=headers
    )

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "CHECKUP_RESULT_LOCKED",
        "message": "소견을 확정한 검진 결과는 확정을 취소한 뒤 수정할 수 있습니다.",
        "details": [{"checkupResultId": checkup_result_id}],
    }
    assert (await CheckupResult.get(id=checkup_result_id)).target_name == "홍길동"
    await dispatch.refresh_from_db()
    assert dispatch.summary_state == SummaryState.SUMMARY_CONFIRM
    assert len(await _state_logs(dispatch.id)) == 1
    assert not await AuditLog.filter(action=AuditAction.CHECKUP_RESULT_UPDATED).exists()


async def test_update_checkup_result_sent_returns_409_and_saves_nothing(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_items()
    checkup_result_id = await _registered(client, headers)
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result_id).update(
        send_state=SendState.WAIT
    )

    response = await client.put(
        f"{_URL}/{checkup_result_id}", json=_body(targetName="김철수"), headers=headers
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_LOCKED"
    assert response.json()["error"]["details"] == [{"checkupResultId": checkup_result_id}]
    assert (await CheckupResult.get(id=checkup_result_id)).target_name == "홍길동"
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    assert len(await _state_logs(dispatch.id)) == 1
    assert not await AuditLog.filter(action=AuditAction.CHECKUP_RESULT_UPDATED).exists()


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
