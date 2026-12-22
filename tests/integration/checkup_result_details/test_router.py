"""검진 결과 상세 API 통합 테스트 — HTTP 요청부터 DB 까지."""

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
from app.enums.audit_logs import AuditActorType
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import CheckupType, SendState, SummaryKind, SummaryState
from app.lib.timezones import to_kst
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)
from tests.logins import post_login

# KST 2026-12-01 0시
_CHECKUP_DATE = datetime(2026, 11, 30, 15, tzinfo=UTC)
_EDITED_AT = datetime(2026, 12, 2, 1, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _given_result(
    center: CheckupCenter, *, account: Account | None = None
) -> tuple[CheckupResult, CheckupResultDispatch]:
    checkup_result = await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        center=center,
        checkup_type=CheckupType.RECRUIT,
        checkup_date=_CHECKUP_DATE,
    )
    dispatch = await CheckupResultDispatch.create(
        checkup_result=checkup_result,
        account=account,
        target_phone="01012345678",
        resv_type="WALK_IN",
        summary_state=SummaryState.AI_SUMMARY_SUCCESS,
        summary_edited_at=_EDITED_AT,
    )
    return checkup_result, dispatch


async def _get(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Any:
    await register_access_reason(client, headers, checkup_result_id)
    return await client.get(f"/api/v1/checkup-results/{checkup_result_id}", headers=headers)


async def test_get_checkup_result_returns_target_checkup_groups_and_latest_summary(
    client: AsyncClient,
) -> None:
    writer = await create_account(account_role=AccountRole.ADMIN)
    center = await create_checkup_center(code="H00007", name_kor="강남센터")
    checkup_result, dispatch = await _given_result(center, account=writer)
    specimen = await create_large_checkup(code="CA1", name="검체검사")
    blood = await create_middle_checkup(code="EX01", name="혈액검사", large_checkup=specimen)
    urine = await create_middle_checkup(code="EX02", name="소변검사", large_checkup=specimen)
    sugar = await create_small_checkup(code="CH131", name="공복혈당", middle_checkup=blood)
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
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="AI 소견", status=SummaryKind.AI_PRIMARY
    )

    response = await _get(client, await _headers(client, writer), checkup_result.id)

    assert response.status_code == 200, response.text
    no_criteria = {
        "maleMin": None,
        "maleMax": None,
        "femaleMin": None,
        "femaleMax": None,
        "basicGraphType": None,
        "detailGraphType": None,
    }
    assert response.json()["data"] == {
        "id": checkup_result.id,
        "resvType": "WALK_IN",
        "summaryState": "AI_SUMMARY_SUCCESS",
        "sendState": "UNAVAILABLE",
        "target": {
            "name": "홍길동",
            "gender": 1,
            "birthday": "1980-01-02",
            "phone": "01012345678",
            "isThirdParty": True,
        },
        "checkup": {
            "centerCode": "H00007",
            "centerName": "강남센터",
            "checkupType": "RECRUIT",
            "checkupDate": "2026-12-01",
        },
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
                    },
                    {
                        "smallCheckupCode": "CH140",
                        "name": "HDL",
                        "value": "50",
                        "unit": "mg/dL",
                        "isPositive": None,
                        "isWarning": False,
                        **no_criteria,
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
                        **no_criteria,
                    }
                ],
            },
        ],
        "summary": {"summary": "AI 소견", "status": "AI_PRIMARY"},
        "hospitalSummary": "병원 소견",
        "editedAt": "2026-12-02T10:00:00+09:00",
        "createdAt": to_kst(dispatch.created_at).isoformat(timespec="seconds"),
        "accountName": writer.name,
    }


async def test_get_checkup_result_without_summary_details_and_writer(client: AsyncClient) -> None:
    center = await create_checkup_center()
    checkup_result, _ = await _given_result(center)
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await _get(client, await _headers(client, admin), checkup_result.id)

    data = response.json()["data"]
    assert (data["resultGroups"], data["summary"], data["accountName"]) == ([], None, None)
    assert data["hospitalSummary"] is None


@pytest.mark.parametrize(
    ("summary_state", "send_state", "expected"),
    [
        (SummaryState.AI_SUMMARY_SUCCESS, None, "UNAVAILABLE"),
        (SummaryState.SUMMARY_CONFIRM, None, "AVAILABLE"),
        (SummaryState.SUMMARY_CONFIRM, SendState.WAIT, "WAIT"),
        (SummaryState.SUMMARY_CONFIRM, SendState.CANCEL, "CANCEL"),
    ],
)
async def test_get_checkup_result_send_state_follows_follow_up_list_rule(
    client: AsyncClient,
    summary_state: SummaryState,
    send_state: SendState | None,
    expected: str,
) -> None:
    center = await create_checkup_center()
    checkup_result, dispatch = await _given_result(center)
    await CheckupResultDispatch.filter(id=dispatch.id).update(
        summary_state=summary_state, send_state=send_state
    )
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await _get(client, await _headers(client, admin), checkup_result.id)

    assert response.json()["data"]["sendState"] == expected


async def test_get_checkup_result_summary_skips_hospital_summary(client: AsyncClient) -> None:
    # 병원 소견은 종합소견의 재료라 summary 에 넣지 않는다 (2026-12-18 결정)
    center = await create_checkup_center()
    checkup_result, dispatch = await _given_result(center)
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )

    only_hospital = (await _get(client, headers, checkup_result.id)).json()["data"]
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="AI 소견", status=SummaryKind.AI_SECONDARY
    )
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="고친 병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )
    after_ai = (await _get(client, headers, checkup_result.id)).json()["data"]

    assert (only_hospital["summary"], only_hospital["hospitalSummary"]) == (None, "병원 소견")
    assert after_ai["summary"] == {"summary": "AI 소견", "status": "AI_SECONDARY"}
    assert after_ai["hospitalSummary"] == "고친 병원 소견"


async def test_get_checkup_result_hospital_summary_is_latest_and_cleared_is_null(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    checkup_result, dispatch = await _given_result(center)
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="처음 소견", status=SummaryKind.HUMAN_PRIMARY
    )
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="고친 소견", status=SummaryKind.HUMAN_PRIMARY
    )
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="확정 소견", status=SummaryKind.HUMAN_CONFIRMED
    )

    latest = (await _get(client, headers, checkup_result.id)).json()["data"]
    # 지우면 빈 글 한 줄이 쌓인다 (2026-12-18 결정)
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="", status=SummaryKind.HUMAN_PRIMARY
    )
    cleared = (await _get(client, headers, checkup_result.id)).json()["data"]

    assert latest["hospitalSummary"] == "고친 소견"
    assert latest["summary"] == {"summary": "확정 소견", "status": "HUMAN_CONFIRMED"}
    assert cleared["hospitalSummary"] is None


async def test_get_checkup_result_records_view_access_log(client: AsyncClient) -> None:
    own = await create_checkup_center()
    checkup_result, _ = await _given_result(own)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    headers = {
        **await _headers(client, account),
        "User-Agent": "Chrome/1",
        "X-Request-ID": "req-view-1",
    }

    await _get(client, headers, checkup_result.id)

    saved = await AccessLog.get()
    assert (saved.account_id, saved.actor_type, saved.center_id, saved.action) == (
        account.id,
        AuditActorType.USER,
        own.id,
        AccessAction.VIEW,
    )
    assert (saved.checkup_result_id, saved.detail) == (checkup_result.id, None)
    assert (saved.user_agent, saved.request_id) == ("Chrome/1", "req-view-1")


async def test_get_checkup_result_unknown_id_returns_404_without_access_log(
    client: AsyncClient,
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await _get(client, await _headers(client, admin), 999_999)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert await AccessLog.all().count() == 0


async def test_get_checkup_result_hospital_other_center_returns_403_without_access_log(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group)
    sibling = await create_checkup_center(group=group)
    checkup_result, _ = await _given_result(sibling)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await _get(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await AccessLog.all().count() == 0


async def test_get_checkup_result_hospital_group_scope_sees_group_center(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    sibling = await create_checkup_center(group=group)
    checkup_result, _ = await _given_result(sibling)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await _get(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 200


async def test_get_checkup_result_hospital_not_operating_center_returns_403(
    client: AsyncClient,
) -> None:
    own = await create_checkup_center(is_operation=False)
    checkup_result, _ = await _given_result(own)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await _get(client, await _headers(client, account), checkup_result.id)

    assert response.status_code == 403


async def test_get_checkup_result_admin_sees_not_operating_center(client: AsyncClient) -> None:
    center = await create_checkup_center(is_operation=False)
    checkup_result, _ = await _given_result(center)
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await _get(client, await _headers(client, admin), checkup_result.id)

    assert response.status_code == 200


async def test_get_checkup_result_bulk_template_path_is_not_detail(client: AsyncClient) -> None:
    # 고정 경로가 상세보다 먼저 맞는다.
    admin = await create_account(account_role=AccountRole.ADMIN)

    response = await client.get(
        "/api/v1/checkup-results/bulk-template", headers=await _headers(client, admin)
    )

    assert response.status_code == 200
    assert await AccessLog.all().count() == 0


async def test_get_checkup_result_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get("/api/v1/checkup-results/1")

    assert response.status_code == 401


async def test_get_checkup_result_groups_by_small_checkup_large_and_middle(
    client: AsyncClient,
) -> None:
    # 대분류는 소분류의 대분류다 (기존 차트와 같음). 중분류가 같아도 대분류가 다르면 나눈다.
    writer = await create_account(account_role=AccountRole.ADMIN)
    checkup_result, _ = await _given_result(await create_checkup_center(), account=writer)
    blood_large = await create_large_checkup(code="CA1", name="혈액")
    other_large = await create_large_checkup(code="CA2", name="기타")
    middle = await create_middle_checkup(code="EX01", name="지질", large_checkup=blood_large)
    first = await create_small_checkup(code="CH131", middle_checkup=middle)
    moved = await create_small_checkup(code="CH132", middle_checkup=middle)
    await SmallCheckup.filter(id=moved.id).update(large_checkup_id=other_large.id)
    for small_checkup in (first, moved):
        await CheckupResultDetail.create(
            checkup_result=checkup_result, small_checkup=small_checkup, value="1"
        )

    response = await _get(client, await _headers(client, writer), checkup_result.id)

    groups = response.json()["data"]["resultGroups"]
    assert [
        (group["largeCheckupCode"], group["largeCheckupName"], group["middleCheckupCode"])
        for group in groups
    ] == [("CA1", "혈액", "EX01"), ("CA2", "기타", "EX01")]
    assert [[item["smallCheckupCode"] for item in group["items"]] for group in groups] == [
        ["CH131"],
        ["CH132"],
    ]
