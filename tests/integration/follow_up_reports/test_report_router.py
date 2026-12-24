"""추적관찰 보고서 조회 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultSummary,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import CheckupType, SendState, SummaryKind
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)
from tests.logins import post_login

_URL = "/api/v1/follow-up-reports"
# KST 2026-12-01 0시. UTC 로는 전날이다
_CHECKUP_DATE = datetime(2026, 11, 30, 15, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _hospital_headers(client: AsyncClient, center: CheckupCenter) -> dict[str, str]:
    return await _headers(
        client, await create_account(account_role=AccountRole.USER, center_id=center.id)
    )


async def _given_result(
    center: CheckupCenter,
    *,
    birthday: date | None = date(1980, 1, 2),
    send_state: SendState | None = None,
) -> tuple[CheckupResult, CheckupResultDispatch]:
    checkup_result = await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name="홍길동",
        target_gender=1,
        target_birthday=birthday,
        center=center,
        checkup_type=CheckupType.RECRUIT,
        checkup_date=_CHECKUP_DATE,
    )
    dispatch = await CheckupResultDispatch.create(
        checkup_result=checkup_result,
        target_phone="01012345678",
        resv_type="WALK_IN",
        send_state=send_state,
    )
    return checkup_result, dispatch


async def _get(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Any:
    return await client.get(f"{_URL}/{checkup_result_id}", headers=headers)


async def test_get_follow_up_report_returns_whole_report(client: AsyncClient) -> None:
    center = await create_checkup_center(name_kor="강남센터")
    checkup_result, dispatch = await _given_result(center)
    specimen = await create_large_checkup(code="CA1", name="검체검사")
    blood = await create_middle_checkup(code="EX01", name="혈액검사", large_checkup=specimen)
    urine = await create_middle_checkup(code="EX02", name="소변검사", large_checkup=specimen)
    sugar = await create_small_checkup(code="CH131", name="공복혈당", middle_checkup=blood)
    await SmallCheckup.filter(id=sugar.id).update(
        detail="혈액 속 포도당 농도",
        method="채혈",
        method_source="서울아산병원, 세브란스병원,",
        precaution="8시간 금식",
        gender=3,
    )
    protein = await create_small_checkup(code="CH201", name="요단백", middle_checkup=urine)
    hdl = await create_small_checkup(code="CH140", name="HDL", middle_checkup=blood)
    criteria = await create_small_checkup_criteria(small_checkup=sugar)
    # 저장한 순서: 공복혈당(혈액) → 요단백(소변) → HDL(혈액)
    await CheckupResultDetail.create(
        checkup_result=checkup_result,
        small_checkup=sugar,
        small_checkup_criteria=criteria,
        value="105",
        unit="mg/dL",
        is_warning=True,
    )
    await CheckupResultDetail.create(
        checkup_result=checkup_result, small_checkup=protein, value="음성", is_positive=False
    )
    await CheckupResultDetail.create(
        checkup_result=checkup_result, small_checkup=hdl, value="50", unit="mg/dL"
    )
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )

    response = await _get(client, await _hospital_headers(client, center), checkup_result.id)

    assert response.status_code == 200, response.text
    no_criteria_and_guide: dict[str, Any] = {
        "maleMin": None,
        "maleMax": None,
        "femaleMin": None,
        "femaleMax": None,
        "basicGraphType": None,
        "detailGraphType": None,
        "description": "",
        "method": "",
        "precaution": "",
        "targetGender": None,
        "sources": [],
    }
    assert response.json()["data"] == {
        "id": checkup_result.id,
        "target": {"name": "홍*동", "gender": 1, "age": 46},
        "checkup": {
            "centerName": "강남센터",
            "checkupType": "RECRUIT",
            "checkupDate": "2026-12-01",
        },
        "hospitalSummary": "병원 소견",
        "endoscopyReadings": [],
        "healthAges": [],
        "resultGroups": [
            {
                "largeCheckupCode": "CA1",
                "largeCheckupName": "검체검사",
                "middleCheckupCode": "EX01",
                "middleCheckupName": "혈액검사",
                "items": [
                    {
                        "smallCheckupCode": "CH131",
                        "name": "공복혈당",
                        "value": "105",
                        "unit": "mg/dL",
                        "isPositive": None,
                        "isWarning": True,
                        "maleMin": 40.0,
                        "maleMax": 60.0,
                        "femaleMin": 50.0,
                        "femaleMax": 70.0,
                        "basicGraphType": 0,
                        "detailGraphType": 1,
                        "description": "혈액 속 포도당 농도",
                        "method": "채혈",
                        "precaution": "8시간 금식",
                        "targetGender": 3,
                        "sources": ["서울아산병원", "세브란스병원"],
                    },
                    {
                        "smallCheckupCode": "CH140",
                        "name": "HDL",
                        "value": "50",
                        "unit": "mg/dL",
                        "isPositive": None,
                        "isWarning": False,
                        **no_criteria_and_guide,
                    },
                ],
            },
            {
                "largeCheckupCode": "CA1",
                "largeCheckupName": "검체검사",
                "middleCheckupCode": "EX02",
                "middleCheckupName": "소변검사",
                "items": [
                    {
                        "smallCheckupCode": "CH201",
                        "name": "요단백",
                        "value": "음성",
                        "unit": "",
                        "isPositive": False,
                        "isWarning": False,
                        **no_criteria_and_guide,
                    }
                ],
            },
        ],
    }


async def test_get_follow_up_report_endoscopy_readings_have_type_and_skip_blank(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center)
    for code, value in [
        ("CH242", "용종 1개"),
        ("CH238", "만성 위염"),
        ("CH239", "역류성 식도염"),
        # 경비내시경은 검사 항목에만 나온다
        ("CH241", "표재성 위염"),
        ("CH230", "이상 없음"),
        # 값이 빈칸뿐이면 판독문에 넣지 않는다
        ("CH231", " "),
    ]:
        await CheckupResultDetail.create(
            checkup_result=checkup_result,
            small_checkup=await create_small_checkup(code=code, name=f"검사 {code}"),
            value=value,
        )

    response = await _get(client, await _hospital_headers(client, center), checkup_result.id)

    data = response.json()["data"]
    assert data["endoscopyReadings"] == [
        {"endoscopyType": "COLONOSCOPY", "name": "검사 CH242", "content": "용종 1개"},
        {"endoscopyType": "GASTROSCOPY", "name": "검사 CH238", "content": "만성 위염"},
        {"endoscopyType": "GASTROSCOPY", "name": "검사 CH239", "content": "역류성 식도염"},
        {"endoscopyType": "COLONOSCOPY", "name": "검사 CH230", "content": "이상 없음"},
    ]
    assert sum(len(group["items"]) for group in data["resultGroups"]) == 6


async def test_get_follow_up_report_deleted_small_checkup_keeps_value(client: AsyncClient) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center)
    await CheckupResultDetail.create(checkup_result=checkup_result, small_checkup=None, value="7")

    response = await _get(client, await _hospital_headers(client, center), checkup_result.id)

    group = response.json()["data"]["resultGroups"][0]
    item = group["items"][0]
    assert (group["largeCheckupCode"], group["middleCheckupCode"]) == ("", "")
    assert (item["smallCheckupCode"], item["name"], item["value"]) == ("", "", "7")
    assert (item["description"], item["method"], item["sources"]) == ("", "", [])
    assert (item["precaution"], item["targetGender"]) == ("", None)


@pytest.mark.parametrize(
    ("birthday", "expected"),
    [
        # 검진일(KST 2026-12-01)이 생일이면 한 살을 더한다
        (date(1980, 12, 1), 46),
        (date(1980, 12, 2), 45),
        (None, None),
    ],
)
async def test_get_follow_up_report_age_is_on_checkup_date_in_kst(
    client: AsyncClient, birthday: date | None, expected: int | None
) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center, birthday=birthday)

    response = await _get(client, await _hospital_headers(client, center), checkup_result.id)

    assert response.json()["data"]["target"]["age"] == expected


async def test_get_follow_up_report_hospital_summary_is_latest_and_cleared_is_null(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    checkup_result, dispatch = await _given_result(center)
    headers = await _hospital_headers(client, center)
    summaries = []
    # 지우면 빈 글 한 줄이 쌓인다
    for summary in (None, "처음 소견", "고친 소견", ""):
        if summary is not None:
            await CheckupResultSummary.create(
                dispatch=dispatch, summary=summary, status=SummaryKind.HUMAN_PRIMARY
            )
        response = await _get(client, headers, checkup_result.id)
        summaries.append(response.json()["data"]["hospitalSummary"])

    assert summaries == [None, "처음 소견", "고친 소견", None]


@pytest.mark.parametrize("send_state", [None, *SendState])
async def test_get_follow_up_report_opens_in_any_send_state(
    client: AsyncClient, send_state: SendState | None
) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center, send_state=send_state)

    response = await _get(client, await _hospital_headers(client, center), checkup_result.id)

    assert response.status_code == 200


async def test_get_follow_up_report_admin_needs_access_reason_and_records_view(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center)
    admin = await create_account(account_role=AccountRole.ADMIN)
    headers = await _headers(client, admin)

    without_reason = await _get(client, headers, checkup_result.id)
    logs_without_reason = await AccessLog.all().count()
    await register_access_reason(client, headers, checkup_result.id)
    with_reason = await _get(client, headers, checkup_result.id)

    assert without_reason.status_code == 403
    assert without_reason.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"
    assert logs_without_reason == 0
    assert with_reason.status_code == 200
    assert with_reason.json()["data"]["target"]["name"] == "홍*동"
    saved = await AccessLog.get()
    assert (saved.account_id, saved.action, saved.checkup_result_id) == (
        admin.id,
        AccessAction.VIEW,
        checkup_result.id,
    )


async def test_get_follow_up_report_hospital_records_view(client: AsyncClient) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center)

    await _get(client, await _hospital_headers(client, center), checkup_result.id)

    saved = await AccessLog.get()
    assert (saved.action, saved.checkup_result_id, saved.center_id) == (
        AccessAction.VIEW,
        checkup_result.id,
        center.id,
    )


async def test_get_follow_up_report_other_center_returns_403_without_access_log(
    client: AsyncClient,
) -> None:
    checkup_result, _ = await _given_result(await create_checkup_center())
    headers = await _hospital_headers(client, await create_checkup_center())

    response = await _get(client, headers, checkup_result.id)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await AccessLog.all().count() == 0


async def test_get_follow_up_report_unknown_id_returns_404_without_access_log(
    client: AsyncClient,
) -> None:
    headers = await _hospital_headers(client, await create_checkup_center())

    response = await _get(client, headers, 999_999)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert await AccessLog.all().count() == 0


async def test_get_follow_up_report_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(f"{_URL}/1")

    assert response.status_code == 401
