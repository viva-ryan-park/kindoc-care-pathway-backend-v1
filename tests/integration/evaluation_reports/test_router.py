"""유소견 보고서 조회 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.db.models import (
    AccessLog,
    Account,
    BodyPart,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultSummary,
    SmallCheckup,
    SmallCheckupCriteria,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import EvaluationLevel, EvaluationState, SummaryKind
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
)
from tests.logins import post_login

_VIEWABLE = [EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT]


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _hospital_headers(client: AsyncClient, center: CheckupCenter) -> dict[str, str]:
    return await _headers(
        client, await create_account(account_role=AccountRole.USER, center_id=center.id)
    )


async def _given_dispatch(
    center: CheckupCenter, state: EvaluationState = EvaluationState.AI_CONFIRM
) -> CheckupResultDispatch:
    checkup_result = await create_checkup_result(center=center)
    # KST 2026-12-01 0시. UTC 로는 전날이다
    await CheckupResult.filter(id=checkup_result.id).update(
        checkup_date=datetime(2026, 11, 30, 15, tzinfo=UTC)
    )
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_state=state)
    return dispatch


async def _get(client: AsyncClient, headers: dict[str, str], checkup_result_id: int) -> Response:
    return await client.get(f"/api/v1/evaluation-reports/{checkup_result_id}", headers=headers)


async def _create_item(code: str, large_code: str, *, unit: str = "") -> SmallCheckup:
    middle = await create_middle_checkup(large_checkup=await create_large_checkup(code=large_code))
    return await create_small_checkup(
        code=code, name=f"검사 {code}", middle_checkup=middle, unit=unit
    )


async def _given_detail(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup | None,
    criteria: SmallCheckupCriteria | None = None,
    *,
    value: str = "55",
    is_warning: bool = False,
) -> None:
    await CheckupResultDetail.create(
        checkup_result_id=dispatch.checkup_result_id,
        small_checkup=small_checkup,
        small_checkup_criteria=criteria,
        value=value,
        unit="mg/dL",
        is_warning=is_warning,
    )


async def _criteria(small_checkup: SmallCheckup, **values: Any) -> SmallCheckupCriteria:
    criteria = await create_small_checkup_criteria(small_checkup=small_checkup)
    await SmallCheckupCriteria.filter(id=criteria.id).update(**values)
    return await SmallCheckupCriteria.get(id=criteria.id)


async def test_get_evaluation_report_returns_whole_report(client: AsyncClient) -> None:
    center = await create_checkup_center(name_kor="강남센터")
    dispatch = await _given_dispatch(center)
    sugar = await _create_item("CH164", "CA1", unit="mg/dL")
    criteria = await create_small_checkup_criteria(small_checkup=sugar)
    await SmallCheckupCriteria.filter(id=criteria.id).update(basic_graph_type=3)
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=sugar)
    blood = await BodyPart.create(code="etc_blood", name="기타·혈액", sort_order=10)
    await SmallCheckup.filter(id=sugar.id).update(body_part_id=blood.id, reference="GC Labs")
    await _given_detail(dispatch, sugar, criteria, value="160", is_warning=True)
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "id": dispatch.checkup_result_id,
        "target": {"name": "홍길동", "gender": 1, "age": 46},
        "checkupDate": "2026-12-01",
        "center": {
            "name": "강남센터",
            "address": "서울 강남구 테헤란로 123, 5층",
            "tel": "0212345678",
        },
        "hospitalSummary": "병원 소견",
        "evaluations": [
            {
                "smallCheckupCode": "CH164",
                "smallCheckupName": "검사 CH164",
                "level": "HIGH",
                "originValue": "160",
                "unit": "mg/dL",
                "basicGraphType": 3,
            }
        ],
        "totalCount": 1,
        "cautionCount": 1,
        "bodyParts": [
            {"code": "etc_blood", "name": "기타·혈액", "totalCount": 1, "cautionCount": 1}
        ],
        "results": [
            {
                "smallCheckupCode": "CH164",
                "smallCheckupName": "검사 CH164",
                "bodyPartCode": "etc_blood",
                "largeCheckupCode": "CA1",
                "largeCheckupName": "혈액",
                "value": "160",
                "unit": "mg/dL",
                "normalMin": 40.0,
                "normalMax": 60.0,
                "reference": "GC Labs",
                "basicGraphType": 3,
                "isCaution": True,
            }
        ],
    }


async def test_evaluations_include_normal_and_skip_unjudged_in_large_checkup_order(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center)
    # 판정한 순서: CA10 → CA2 둘. 같은 대분류 안에서는 판정한 순서를 지킨다
    second_large = await create_middle_checkup(large_checkup=await create_large_checkup(code="CA2"))
    items: list[tuple[SmallCheckup, EvaluationLevel | None]] = [
        (await _create_item("CH1", "CA10"), EvaluationLevel.HIGH),
        (await create_small_checkup(code="CH9", middle_checkup=second_large), EvaluationLevel.LOW),
        (
            await create_small_checkup(code="CH3", middle_checkup=second_large),
            EvaluationLevel.MEDIUM,
        ),
        (await create_small_checkup(code="CH4", middle_checkup=second_large), None),
    ]
    for small_checkup, level in items:
        await create_checkup_result_evaluation(
            dispatch=dispatch, small_checkup=small_checkup, level=level
        )
    # 다른 결과의 판정은 섞이지 않는다
    await create_checkup_result_evaluation()

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    evaluations = response.json()["data"]["evaluations"]
    assert [(item["smallCheckupCode"], item["level"]) for item in evaluations] == [
        ("CH9", "LOW"),
        ("CH3", "MEDIUM"),
        ("CH1", "HIGH"),
    ]


async def test_basic_graph_type_follows_active_criteria(client: AsyncClient) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center)
    with_active = await _create_item("CH1", "CA1")
    only_old = await _create_item("CH2", "CA2")
    for small_checkup, is_active, graph_type in [
        (with_active, True, 2),
        (with_active, False, 4),
        (only_old, False, 4),
    ]:
        criteria = await create_small_checkup_criteria(
            small_checkup=small_checkup, is_active=is_active
        )
        await SmallCheckupCriteria.filter(id=criteria.id).update(basic_graph_type=graph_type)
    for small_checkup in (with_active, only_old):
        await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=small_checkup)

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    evaluations = response.json()["data"]["evaluations"]
    assert [item["basicGraphType"] for item in evaluations] == [2, None]


@pytest.mark.parametrize(
    ("birthday", "expected"),
    [
        # 검진일(KST 2026-12-01)이 생일이면 한 살을 더한다
        (date(1980, 12, 1), 46),
        (date(1980, 12, 2), 45),
        (None, None),
    ],
)
async def test_age_is_on_checkup_date_in_kst(
    client: AsyncClient, birthday: date | None, expected: int | None
) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center)
    await CheckupResult.filter(id=dispatch.checkup_result_id).update(target_birthday=birthday)

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    assert response.json()["data"]["target"]["age"] == expected


async def test_hospital_summary_is_latest_and_cleared_is_null(client: AsyncClient) -> None:
    center = await create_checkup_center(tel="")
    dispatch = await _given_dispatch(center)
    headers = await _hospital_headers(client, center)
    summaries = []
    # 지우면 빈 글 한 줄이 쌓인다
    for summary in (None, "처음 소견", "고친 소견", ""):
        if summary is not None:
            await CheckupResultSummary.create(
                dispatch=dispatch, summary=summary, status=SummaryKind.HUMAN_PRIMARY
            )
        data = (await _get(client, headers, dispatch.checkup_result_id)).json()["data"]
        summaries.append(data["hospitalSummary"])

    assert summaries == [None, "처음 소견", "고친 소견", None]
    # 전화번호도 빈 글이면 null, 판정이 없으면 빈 목록이다
    assert (data["center"]["tel"], data["evaluations"]) == (None, [])


@pytest.mark.parametrize("state", list(EvaluationState))
async def test_report_opens_only_after_confirm(client: AsyncClient, state: EvaluationState) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center, state)

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    if state in _VIEWABLE:
        assert response.status_code == 200
        return
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "EVALUATION_REPORT_NOT_AVAILABLE"
    assert error["details"] == [{"evaluationState": state}]
    # 보여 주지 않았으므로 열람 기록도 남기지 않는다
    assert await AccessLog.all().count() == 0


async def test_admin_needs_access_reason_and_view_is_recorded(client: AsyncClient) -> None:
    dispatch = await _given_dispatch(await create_checkup_center())
    admin = await create_account(account_role=AccountRole.ADMIN)
    headers = await _headers(client, admin)

    without_reason = await _get(client, headers, dispatch.checkup_result_id)
    logs_without_reason = await AccessLog.all().count()
    await register_access_reason(client, headers, dispatch.checkup_result_id)
    with_reason = await _get(client, headers, dispatch.checkup_result_id)

    assert without_reason.status_code == 403
    assert without_reason.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"
    assert logs_without_reason == 0
    assert with_reason.json()["data"]["target"]["name"] == "홍길동"
    saved = await AccessLog.get()
    assert (saved.account_id, saved.action, saved.checkup_result_id) == (
        admin.id,
        AccessAction.VIEW,
        dispatch.checkup_result_id,
    )


async def test_other_center_is_denied_even_before_confirm(client: AsyncClient) -> None:
    dispatch = await _given_dispatch(await create_checkup_center(), EvaluationState.REGISTERED)
    headers = await _hospital_headers(client, await create_checkup_center())

    response = await _get(client, headers, dispatch.checkup_result_id)

    # 다룰 수 없는 센터의 유소견 상태를 알려 주지 않는다
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await AccessLog.all().count() == 0


async def test_unknown_result_returns_404_and_login_is_required(client: AsyncClient) -> None:
    headers = await _hospital_headers(client, await create_checkup_center())

    unknown = await _get(client, headers, 999_999)
    without_login = await _get(client, {}, 999_999)

    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert without_login.status_code == 401


async def test_counts_include_items_without_body_part_and_empty_body_parts(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center)
    # 넣은 순서와 화면에 보이는 순서가 다르다
    kidney = await BodyPart.create(code="kidney", name="신장", sort_order=7)
    await BodyPart.create(code="lung", name="폐", sort_order=3)
    for number, (body_part, graph_type, is_warning) in enumerate(
        [
            (kidney, 2, True),
            (kidney, 2, False),
            # 텍스트 결과는 주의를 판별하지 않아 주의 수에 들어가지 않는다
            (kidney, 0, True),
            # 부위가 없는 검사는 전체 수와 주의 수에만 들어간다
            (None, 1, True),
        ],
        start=1,
    ):
        small_checkup = await _create_item(f"CH{number}", f"CA{number}")
        await SmallCheckup.filter(id=small_checkup.id).update(
            body_part_id=None if body_part is None else body_part.id
        )
        criteria = await _criteria(small_checkup, basic_graph_type=graph_type)
        await _given_detail(dispatch, small_checkup, criteria, is_warning=is_warning)

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    data = response.json()["data"]
    assert (data["totalCount"], data["cautionCount"]) == (4, 2)
    assert data["bodyParts"] == [
        {"code": "lung", "name": "폐", "totalCount": 0, "cautionCount": 0},
        {"code": "kidney", "name": "신장", "totalCount": 3, "cautionCount": 1},
    ]
    assert [(item["bodyPartCode"], item["isCaution"]) for item in data["results"]] == [
        ("kidney", True),
        ("kidney", False),
        ("kidney", None),
        (None, True),
    ]


async def test_results_are_in_large_checkup_order_and_skip_deleted_item(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center)
    second_large = await create_middle_checkup(large_checkup=await create_large_checkup(code="CA2"))
    # 저장한 순서: CA10 → CA2 둘. 같은 대분류 안에서는 저장한 순서를 지킨다
    await _given_detail(dispatch, await _create_item("CH1", "CA10"))
    # 종합소견 소분류(CH673)도 다른 검사와 같게 다룬다
    for code in ("CH673", "CH3"):
        await _given_detail(
            dispatch, await create_small_checkup(code=code, middle_checkup=second_large)
        )
    await _given_detail(dispatch, None)

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    data = response.json()["data"]
    assert [item["smallCheckupCode"] for item in data["results"]] == ["CH673", "CH3", "CH1"]
    assert data["totalCount"] == 3
    # 해석 기준이 연결되지 않은 검사는 범위도 주의도 판별하지 않는다
    without_criteria = data["results"][0]
    assert (
        without_criteria["normalMin"],
        without_criteria["normalMax"],
        without_criteria["basicGraphType"],
        without_criteria["isCaution"],
    ) == (None, None, None, None)


@pytest.mark.parametrize(
    ("gender", "expected"),
    # 남성이 아니면 여성 기준이다. 등록할 때 주의를 계산하는 규칙과 같다
    [(1, (None, 60.0)), (2, (50.0, None)), (None, (50.0, None))],
)
async def test_normal_range_follows_gender_and_zero_is_no_limit(
    client: AsyncClient, gender: int | None, expected: tuple[float | None, float | None]
) -> None:
    center = await create_checkup_center()
    dispatch = await _given_dispatch(center)
    await CheckupResult.filter(id=dispatch.checkup_result_id).update(target_gender=gender)
    small_checkup = await _create_item("CH1", "CA1")
    criteria = await _criteria(
        small_checkup, male_min=0, male_max=60, female_min=50, female_max=None
    )
    await _given_detail(dispatch, small_checkup, criteria)

    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )

    result = response.json()["data"]["results"][0]
    assert (result["normalMin"], result["normalMax"]) == expected
