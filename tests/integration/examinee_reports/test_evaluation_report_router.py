"""수검자 유소견 보고서 API 통합 테스트 — 본인인증부터 보고서까지. 포트원만 흉내 낸다."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx import AsyncClient

from app.db.models import (
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    CheckupResultSummary,
    ExamineeAccessLog,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
    SummaryKind,
)
from app.enums.examinee_reports import ExamineeReportType
from app.examinee_reports.repository import ExamineeReportRepository
from app.examinee_reports.router import EXAMINEE_COOKIE_NAME
from app.lib.tokens import decode_examinee_token, encode_examinee_token
from tests.conftest import TEST_JWT_SECRET
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)
from tests.integration.examinee_reports.conftest import FakePortone
from tests.logins import post_login

_URL = "/api/v1/examinee-reports/evaluation"
_EVALUATION, _FOLLOW_UP = ExamineeReportType.EVALUATION, ExamineeReportType.FOLLOW_UP
_UNKNOWN_KEY = "3f2b8c1e-9a4d-4c7b-8e21-5d6f0a9b1c2d"


@pytest.fixture
async def dispatch() -> CheckupResultDispatch:
    """검토 완료한 질환의심 검사 하나와 병원 종합소견이 있고, 유소견 알림톡을 넣은 결과."""
    checkup_result = await create_checkup_result(
        center=await create_checkup_center(name_kor="강남센터")
    )
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        evaluation_state=EvaluationState.SENDING
    )
    await create_checkup_result_detail(checkup_result=checkup_result)
    small_checkup = await SmallCheckup.all().get()
    await SmallCheckup.all().update(is_evaluation_use=True)
    await CheckupResultEvaluation.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        level=EvaluationLevel.HIGH,
        ai_level=EvaluationLevel.HIGH,
        origin_value="55",
    )
    await CheckupResultEvaluationState.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        review_status=EvaluationReviewStatus.CONFIRMED,
    )
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )
    await _schedule(dispatch, EvaluationSendStatus.RESERVED, is_registered=True)
    return dispatch


async def _schedule(
    dispatch: CheckupResultDispatch, status: EvaluationSendStatus, *, is_registered: bool
) -> None:
    """유소견 알림톡 예약 한 줄. 메시지허브에 넣기 전에 집은 시각이 먼저 남는다."""
    await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch,
        small_checkup=await SmallCheckup.all().get(),
        send_date=date(2027, 1, 5),
        status=status,
        claimed_at=datetime.now(UTC),
        msghub_registered_at=datetime.now(UTC) if is_registered else None,
    )


async def _report_key(dispatch: CheckupResultDispatch) -> str:
    return (await CheckupResult.get(id=dispatch.checkup_result_id)).result_key


def _token(
    report_key: str, report_type: ExamineeReportType = _EVALUATION, minutes: int = 30
) -> str:
    return encode_examinee_token(
        report_type=report_type,
        report_key=report_key,
        expires_at=datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=minutes),
        secret=TEST_JWT_SECRET,
    )


async def _verify(client: AsyncClient, report_key: str) -> httpx.Response:
    return await client.post(
        f"{_URL}/{report_key}/identity-verifications", json={"verificationId": "imp_123456789012"}
    )


async def _get_report(
    client: AsyncClient, report_key: str, token: str | None = None
) -> httpx.Response:
    headers = {} if token is None else {"Cookie": f"{EXAMINEE_COOKIE_NAME}={token}"}
    return await client.get(f"{_URL}/{report_key}/report", headers=headers)


async def _logs() -> list[tuple[int, str]]:
    return [(log.checkup_result_id, log.action) for log in await ExamineeAccessLog.all()]


async def test_verified_examinee_sees_same_report_as_hospital(
    client: AsyncClient, dispatch: CheckupResultDispatch, portone: FakePortone
) -> None:
    # 접수한 뒤 번호를 바꾼 수검자. 유소견 보고서는 연락처를 보지 않는다
    portone.person["phone"] = "01099998888"
    report_key = await _report_key(dispatch)

    verified = await _verify(client, report_key)

    assert verified.status_code == 201, verified.text
    [cookie] = verified.headers.get_list("set-cookie")
    name_and_token, *attributes = cookie.split("; ")
    token = name_and_token.removeprefix(f"{EXAMINEE_COOKIE_NAME}=")
    assert {attribute.lower() for attribute in attributes} == {
        "httponly",
        "secure",
        "samesite=strict",
        "max-age=1800",
        f"path=/api/v1/examinee-reports/evaluation/{report_key}",
    }
    assert decode_examinee_token(token, TEST_JWT_SECRET).report_type == "EVALUATION"

    response = await _get_report(client, report_key, token)

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert await _logs() == [(dispatch.checkup_result_id, "VIEW")]
    for identity in ("1980-01-02", "01012345678", report_key):
        assert identity not in response.text
    data = response.json()["data"]
    assert data.pop("expiresAt") == verified.json()["data"]["expiresAt"]
    hospital_report = await _get_hospital_report(client, dispatch)
    assert hospital_report.pop("id") == dispatch.checkup_result_id
    assert data == hospital_report
    assert (data["target"]["name"], data["hospitalSummary"]) == ("홍길동", "병원 소견")
    assert (len(data["evaluations"]), len(data["results"])) == (1, 1)


async def _get_hospital_report(
    client: AsyncClient, dispatch: CheckupResultDispatch
) -> dict[str, Any]:
    checkup_result = await CheckupResult.get(id=dispatch.checkup_result_id)
    account = await create_account(
        account_role=AccountRole.USER, center_id=checkup_result.center_id
    )
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    response = await client.get(
        f"/api/v1/evaluation-reports/{checkup_result.id}",
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )
    data: dict[str, Any] = response.json()["data"]
    return data


@pytest.mark.parametrize(
    "different", [{"name": "홍길순"}, {"birthday": "1980-01-03"}, {"gender": "female"}]
)
async def test_other_person_is_rejected_and_recorded(
    client: AsyncClient,
    dispatch: CheckupResultDispatch,
    portone: FakePortone,
    different: dict[str, str],
) -> None:
    portone.person |= different

    response = await _verify(client, await _report_key(dispatch))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "EXAMINEE_IDENTITY_MISMATCH"
    assert "set-cookie" not in response.headers
    assert await _logs() == [(dispatch.checkup_result_id, "IDENTITY_MISMATCH")]


@pytest.mark.parametrize(
    ("sent", "status_code"),
    [
        ([], 404),
        # 예약만 했거나, 넣기 전에 취소·실패했거나, 집었지만 들어갔는지 모른다
        ([(EvaluationSendStatus.RESERVED, False)], 404),
        ([(EvaluationSendStatus.CANCEL, False)], 404),
        ([(EvaluationSendStatus.FAIL, False)], 404),
        # 메시지허브에 넣었으면 발송 결과와 관계없이 열린다
        ([(EvaluationSendStatus.RESERVED, True)], 200),
        ([(EvaluationSendStatus.SUCCESS, True)], 200),
        ([(EvaluationSendStatus.FAIL, True)], 200),
        # 보낸 뒤 다시 예약해도 닫히지 않는다
        ([(EvaluationSendStatus.SUCCESS, True), (EvaluationSendStatus.RESERVED, False)], 200),
    ],
)
async def test_report_opens_after_alimtalk_is_put_in_msghub(
    client: AsyncClient,
    dispatch: CheckupResultDispatch,
    portone: FakePortone,
    sent: list[tuple[EvaluationSendStatus, bool]],
    status_code: int,
) -> None:
    await CheckupResultEvaluationSendSchedule.all().delete()
    for status, is_registered in sent:
        await _schedule(dispatch, status, is_registered=is_registered)
    report_key = await _report_key(dispatch)

    response = await _get_report(client, report_key, _token(report_key))

    assert response.status_code == status_code, response.text
    assert len(await _logs()) == (1 if status_code == 200 else 0)
    if status_code == 404:
        error = response.json()["error"]
        assert (error["code"], error["details"]) == ("EXAMINEE_REPORT_NOT_FOUND", None)
    # 본인인증하기 전에는 아직 보내지 않은 결과인지 드러나지 않는다
    entrance = await client.get(f"{_URL}/{report_key}")
    assert (entrance.status_code, entrance.json()["data"]) == (200, {"centerName": "강남센터"})
    assert (await _verify(client, report_key)).status_code == 201


async def test_alimtalk_of_other_result_does_not_open_report(
    client: AsyncClient, dispatch: CheckupResultDispatch
) -> None:
    other = await create_checkup_result_dispatch()
    report_key = await _report_key(other)

    response = await _get_report(client, report_key, _token(report_key))

    assert response.status_code == 404


async def test_report_registered_over_two_years_ago_opens(
    client: AsyncClient, dispatch: CheckupResultDispatch, portone: FakePortone
) -> None:
    await CheckupResult.filter(id=dispatch.checkup_result_id).update(
        created_at=datetime.now(UTC) - timedelta(days=731)
    )
    report_key = await _report_key(dispatch)

    assert (await client.get(f"{_URL}/{report_key}")).status_code == 200
    assert (await _verify(client, report_key)).status_code == 201
    assert (await _get_report(client, report_key, _token(report_key))).status_code == 200


async def test_unknown_link_returns_404_without_portone(
    client: AsyncClient, portone: FakePortone
) -> None:
    responses = [
        await client.get(f"{_URL}/{_UNKNOWN_KEY}"),
        await _verify(client, _UNKNOWN_KEY),
        await _get_report(client, _UNKNOWN_KEY, _token(_UNKNOWN_KEY)),
    ]

    assert [response.status_code for response in responses] == [404, 404, 404]
    assert portone.requests == []


@pytest.mark.parametrize("given", ["none", "expired", "other_result", "follow_up"])
async def test_report_without_verification_returns_401_without_record(
    client: AsyncClient, dispatch: CheckupResultDispatch, given: str
) -> None:
    report_key = await _report_key(dispatch)
    token = {
        "none": None,
        "expired": _token(report_key, minutes=-1),
        "other_result": _token(_UNKNOWN_KEY),
        "follow_up": _token(report_key, _FOLLOW_UP),
    }[given]

    response = await _get_report(client, report_key, token)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "IDENTITY_VERIFICATION_REQUIRED"
    assert "홍길동" not in response.text
    assert await _logs() == []


async def test_report_is_not_shown_when_record_fails(
    client: AsyncClient, dispatch: CheckupResultDispatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        ExamineeReportRepository, "create_access_log", AsyncMock(side_effect=RuntimeError)
    )
    report_key = await _report_key(dispatch)

    response = await _get_report(client, report_key, _token(report_key))

    assert response.status_code == 500
    assert "병원 소견" not in response.text
