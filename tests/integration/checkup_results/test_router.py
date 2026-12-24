"""검진 결과 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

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
    SummaryKind,
    SummaryState,
)
from tests.conftest import TEST_AI_CALLBACK_API_KEY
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


def _body(center_code: str, **fields: Any) -> dict[str, Any]:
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


async def _given_hdl() -> None:
    small_checkup = await create_small_checkup(
        code="CH131", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL
    )
    await create_small_checkup_criteria(small_checkup=small_checkup)


async def _state_logs(dispatch_id: int) -> list[tuple[str, str, int | None]]:
    """종합소견 상태 이력 (구분, 상태, 바꾼 계정). 남긴 순서. 발송·유소견 이력은 따로 본다."""
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.SUMMARY
    ).order_by("id")
    return [(log.state_type, log.state, log.account_id) for log in logs]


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


async def test_create_checkup_result_saves_all_and_returns_201(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    headers = await _headers(client, admin)
    center = await create_checkup_center(code="H00007")
    small_checkup = await create_small_checkup(
        code="CH131", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL
    )
    criteria = await create_small_checkup_criteria(small_checkup=small_checkup)
    await create_small_checkup(code="CH673")
    body = _body(
        "h00007",
        details=[{"smallCheckupCode": "CH131", "value": "35"}],
        hospitalSummary="  이상 소견 없음 ",
    )

    response = await client.post(_URL, json=body, headers=headers)

    assert response.status_code == 201
    checkup_result = await CheckupResult.get()
    # 저장한 뒤 AI 서버에 큐 등록을 보내 소견생성중이 된다
    assert response.json()["data"] == {
        "id": checkup_result.id,
        "summaryState": "AI_SUMMARY_PROCESSING",
    }
    assert innerpink.paths() == ["/queue/enqueue"]
    assert checkup_result.target_name == "홍길동"
    assert checkup_result.target_gender == 1
    assert checkup_result.target_birthday == date(1980, 1, 2)
    assert checkup_result.center_id == center.id
    assert checkup_result.checkup_type == CheckupType.TOTAL
    # 2026-12-01 0시 KST
    assert checkup_result.checkup_date == datetime(2026, 11, 30, 15, tzinfo=UTC)
    assert checkup_result.identity_key == build_identity_key(
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        target_phone="01012345678",
        center_id=center.id,
        checkup_date=datetime(2026, 11, 30, 15, tzinfo=UTC),
    )
    [detail] = await CheckupResultDetail.filter(checkup_result_id=checkup_result.id)
    assert detail.small_checkup_id == small_checkup.id
    assert detail.small_checkup_criteria_id == criteria.id
    assert detail.value == "35"
    assert detail.unit == "mg/dL"
    assert detail.is_warning is True
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result.id)
    assert dispatch.account_id == admin.id
    assert dispatch.resv_type == ReservationType.WALK_IN
    assert dispatch.target_phone == "01012345678"
    assert dispatch.is_third_party is True
    assert dispatch.summary_edited_at is not None
    assert dispatch.summary_edited_at >= dispatch.created_at.replace(microsecond=0)
    assert dispatch.summary_state == SummaryState.AI_SUMMARY_PROCESSING
    assert dispatch.transaction_id == innerpink.body()["transaction_id"]
    assert dispatch.ai_requested_at is not None
    assert dispatch.send_state is None
    # 유소견도 같은 요청으로 분류중이 되고, 같은 요청 번호를 남긴다 (변경자 없음)
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING
    assert dispatch.evaluation_transaction_id == innerpink.body()["transaction_id"]
    assert dispatch.evaluation_edited_at is None
    assert await _evaluation_logs(dispatch.id) == [("AI_PROCESSING", None)]
    [summary] = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert summary.summary == "이상 소견 없음"
    # 등록은 등록한 계정, AI 요청 결과는 시스템(변경자 없음)
    assert await _state_logs(dispatch.id) == [
        ("SUMMARY", "REGISTERED", admin.id),
        ("SUMMARY", "AI_SUMMARY_PROCESSING", None),
    ]
    # 등록하면 바로 발송가능이다
    assert await _send_logs(dispatch.id) == [("AVAILABLE", admin.id)]
    assert summary.status == SummaryKind.HUMAN_PRIMARY
    assert summary.account_id == admin.id
    [log] = await AuditLog.filter(target_type=AuditTargetType.CHECKUP_RESULT)
    assert log.action == AuditAction.CHECKUP_RESULT_CREATED
    assert log.actor_account_id == admin.id
    assert log.target_id == str(checkup_result.id)
    assert log.after_value == {
        "center_id": center.id,
        "checkup_type": "TOTAL",
        "checkup_date": "2026-12-01",
        "detail_count": 1,
        "source": "SINGLE",
    }


async def test_create_checkup_result_same_target_twice_returns_409_with_id(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    first = await client.post(_URL, json=_body(center.code), headers=headers)

    response = await client.post(_URL, json=_body(center.code), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_DUPLICATED"
    assert response.json()["error"]["details"] == [{"checkupResultId": first.json()["data"]["id"]}]
    assert await CheckupResult.all().count() == 1


async def test_create_checkup_result_concurrent_same_target_saves_one(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()

    responses = await asyncio.gather(
        client.post(_URL, json=_body(center.code), headers=headers),
        client.post(_URL, json=_body(center.code), headers=headers),
    )

    assert sorted(response.status_code for response in responses) == [201, 409]
    created = next(response for response in responses if response.status_code == 201)
    duplicated = next(response for response in responses if response.status_code == 409)
    assert duplicated.json()["error"]["code"] == "CHECKUP_RESULT_DUPLICATED"
    assert duplicated.json()["error"]["details"] == [
        {"checkupResultId": created.json()["data"]["id"]}
    ]
    assert await CheckupResult.all().count() == 1


async def test_create_checkup_result_lookup_missed_returns_409_by_unique_key(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    first = await client.post(_URL, json=_body(center.code), headers=headers)
    miss_duplicate_lookup_once(mocker)

    response = await client.post(_URL, json=_body(center.code), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_DUPLICATED"
    assert response.json()["error"]["details"] == [{"checkupResultId": first.json()["data"]["id"]}]
    # 실패한 등록은 결과·진행 상태·감사 기록을 모두 되돌린다
    assert await CheckupResult.all().count() == 1
    assert await CheckupResultDispatch.all().count() == 1
    assert await AuditLog.filter(action=AuditAction.CHECKUP_RESULT_CREATED).count() == 1


async def test_create_checkup_result_other_phone_saves_second(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    await client.post(_URL, json=_body(center.code), headers=headers)

    response = await client.post(
        _URL, json=_body(center.code, targetPhone="01099998888"), headers=headers
    )

    assert response.status_code == 201
    assert await CheckupResult.all().count() == 2
    first, second = await CheckupResult.all().order_by("id")
    # 검진 결과 키는 건마다 새 UUID v4 다
    assert UUID(first.result_key).version == UUID(second.result_key).version == 4
    assert first.result_key != second.result_key


async def test_create_checkup_result_hospital_user_own_center_returns_201(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    headers = await _hospital_headers(client, center)
    await _given_hdl()

    response = await client.post(_URL, json=_body(center.code), headers=headers)

    assert response.status_code == 201


async def test_create_checkup_result_scope_center_group_center_returns_403(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group)
    other = await create_checkup_center(group=group)
    headers = await _hospital_headers(client, own)
    await _given_hdl()

    response = await client.post(_URL, json=_body(other.code), headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert not await CheckupResult.exists()


async def test_create_checkup_result_scope_center_group_group_center_returns_201(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    other = await create_checkup_center(group=group)
    headers = await _hospital_headers(client, own)
    await _given_hdl()

    response = await client.post(_URL, json=_body(other.code), headers=headers)

    assert response.status_code == 201
    assert (await CheckupResult.get()).center_id == other.id


async def test_create_checkup_result_not_operating_center_returns_422(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center(is_operation=False)
    await _given_hdl()

    response = await client.post(_URL, json=_body(center.code), headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CENTER_NOT_OPERATING"


async def test_create_checkup_result_unknown_center_code_returns_404(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await _given_hdl()

    response = await client.post(_URL, json=_body("H99999"), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_CODE_NOT_FOUND"


async def test_create_checkup_result_without_consent_returns_422(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()

    response = await client.post(_URL, json=_body(center.code, isThirdParty=False), headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "THIRD_PARTY_CONSENT_REQUIRED"


async def test_create_checkup_result_unknown_code_returns_422_with_codes(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    details = [
        {"smallCheckupCode": "CH131", "value": "35"},
        {"smallCheckupCode": "CH99999", "value": "1"},
    ]

    response = await client.post(_URL, json=_body(center.code, details=details), headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CHECKUP_CODE_UNKNOWN"
    assert response.json()["error"]["details"] == [{"smallCheckupCodes": ["CH99999"]}]
    assert not await CheckupResult.exists()


async def test_create_checkup_result_inactive_code_returns_422_with_codes(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_hdl()
    await create_small_checkup(code="CH232", is_active=False)
    body = _body(
        "H00007",
        details=[
            {"smallCheckupCode": "CH131", "value": "35"},
            {"smallCheckupCode": "CH232", "value": "1"},
        ],
    )

    response = await client.post(_URL, json=body, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_ALLOWED"
    assert response.json()["error"]["details"] == [{"smallCheckupCodes": ["CH232"]}]
    assert not await CheckupResult.exists()


async def test_create_checkup_result_wrong_format_returns_422(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    details = [{"smallCheckupCode": "CH131", "value": "높음"}]

    response = await client.post(_URL, json=_body(center.code, details=details), headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_VALUE_INVALID"
    assert response.json()["error"]["details"] == [
        {"smallCheckupCode": "CH131", "valueType": "DECIMAL"}
    ]


async def test_create_checkup_result_empty_details_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()

    response = await client.post(_URL, json=_body(center.code, details=[]), headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_create_checkup_result_snake_case_key_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    body = _body(center.code)
    body["target_name"] = body.pop("targetName")

    response = await client.post(_URL, json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_create_checkup_result_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(_URL, json=_body("H00001"))

    assert response.status_code == 401


async def test_create_checkup_result_sends_body_without_phone(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()

    await client.post(_URL, json=_body(center.code, checkupType="RECRUIT"), headers=headers)

    checkup_result = await CheckupResult.get()
    request = innerpink.requests[0]
    assert request.method == "PUT"
    # 키는 Authorization 에 그대로 싣는다
    assert (
        request.headers["Authorization"] == "integration-test-only-innerpink-key"
    )  # pragma: allowlist secret
    body = innerpink.body()
    assert body["examinee_id"] == checkup_result.result_key
    assert body["checkup_type"] == "채용"
    assert body["checkup_date"] == "2026-12-01"
    assert body["user_key"].startswith("WALKIN#")
    # 연락처는 보내지 않는다 (user_key 를 만들 때만 쓴다)
    assert "01012345678" not in request.content.decode()


async def test_create_checkup_result_ai_server_failure_returns_201_with_fail(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    innerpink.status_codes["/queue/enqueue"] = 500

    response = await client.post(_URL, json=_body(center.code), headers=headers)

    # 보내지 못해도 등록은 성공이다
    assert response.status_code == 201
    assert response.json()["data"]["summaryState"] == "AI_SUMMARY_FAIL"
    dispatch = await CheckupResultDispatch.get()
    assert dispatch.summary_state == SummaryState.AI_SUMMARY_FAIL
    assert dispatch.transaction_id == innerpink.body()["transaction_id"]
    assert [state for _, state, _ in await _state_logs(dispatch.id)] == [
        "REGISTERED",
        "AI_SUMMARY_FAIL",
    ]
    assert dispatch.evaluation_state == EvaluationState.AI_FAILURE
    assert dispatch.evaluation_transaction_id == innerpink.body()["transaction_id"]
    assert await _evaluation_logs(dispatch.id) == [("AI_FAILURE", None)]


async def test_create_checkup_result_then_ai_evaluation_callback_sets_success(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await _given_hdl()
    await client.post(_URL, json=_body(center.code), headers=headers)

    # AI 서버는 받은 examinee_id(검진 결과 키)와 요청 번호로 콜백을 보낸다
    response = await client.post(
        "/api/v1/result/evaluation/callback/success",
        json={
            "result_key": innerpink.body()["examinee_id"],
            "transaction_id": innerpink.body()["transaction_id"],
            "evaluations": [],
        },
        headers={"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY},
    )

    assert response.status_code == 201
    dispatch = await CheckupResultDispatch.get()
    assert dispatch.evaluation_state == EvaluationState.AI_SUCCESS
    assert await _evaluation_logs(dispatch.id) == [
        ("AI_PROCESSING", None),
        ("AI_SUCCESS", None),
    ]
