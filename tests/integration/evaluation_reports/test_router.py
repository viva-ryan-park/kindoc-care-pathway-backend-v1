"""유소견 보고서 조회 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import asyncio
import contextvars
from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient, Response
from pytest_mock import MockerFixture

from app.db.models import (
    AccessLog,
    Account,
    BodyPart,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationState,
    CheckupResultSummary,
    EvaluationCenterDefaultText,
    EvaluationCycle,
    EvaluationDefaultText,
    EvaluationDefaultTextVersion,
    SmallCheckup,
    SmallCheckupCriteria,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    EvaluationClassifyFailReason,
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationReviewStatus,
    EvaluationState,
    SummaryKind,
)
from app.evaluation_followups.repository import EvaluationFollowupRepository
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
)
from tests.logins import post_login

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_PENDING, _CONFIRMED = EvaluationReviewStatus.PENDING, EvaluationReviewStatus.CONFIRMED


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


async def _judged(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None = _HIGH,
    review_status: EvaluationReviewStatus = _CONFIRMED,
    *,
    cycle_months: int | None = None,
) -> None:
    """판정 대상 검사의 판정과 검토 상태. cycle_months 는 이 등급의 기준 주기다."""
    await SmallCheckup.filter(id=small_checkup.id).update(is_evaluation_use=True)
    await CheckupResultEvaluation.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        level=level,
        ai_level=level,
        origin_value="160",
    )
    await CheckupResultEvaluationState.create(
        dispatch=dispatch, small_checkup=small_checkup, review_status=review_status
    )
    if cycle_months is not None and level is not None:
        await EvaluationCycle.create(
            small_checkup=small_checkup, level=level, cycle_months=cycle_months, lead_days=14
        )


async def _default_text(level: EvaluationLevel, text: str) -> EvaluationDefaultText:
    version, _ = await EvaluationDefaultTextVersion.get_or_create(
        version=901, defaults={"published_at": datetime.now(UTC)}
    )
    return await EvaluationDefaultText.create(version=version, level=level, text=text)


async def _save_settings(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    default_text: EvaluationDefaultText,
) -> None:
    """확정할 때 저장한 안내와 추적 설정. 발송일을 직접 지정했다."""
    await CheckupResultEvaluationGuide.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        applied_default_text=default_text,
        required_text="고친 문구",
        required_text_source=EvaluationRequiredTextSource.CUSTOM,
        additional_text="금식하고 오세요",
    )
    await CheckupResultEvaluationFollowup.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        cycle_months=0,
        lead_days=0,
        cycle_source=EvaluationCycleSource.SELECTED,
        custom_send_date=date(2027, 1, 5),
    )


async def _evaluations(
    client: AsyncClient, dispatch: CheckupResultDispatch
) -> list[dict[str, Any]]:
    """그 병원 담당자로 연 보고서의 유소견 카드."""
    center = await (await dispatch.checkup_result).center
    response = await _get(
        client, await _hospital_headers(client, center), dispatch.checkup_result_id
    )
    assert response.status_code == 200, response.text
    evaluations: list[dict[str, Any]] = response.json()["data"]["evaluations"]
    return evaluations


async def test_get_evaluation_report_returns_whole_report(client: AsyncClient) -> None:
    center = await create_checkup_center(name_kor="강남센터")
    dispatch = await _given_dispatch(center)
    sugar = await _create_item("CH164", "CA1", unit="mg/dL")
    criteria = await create_small_checkup_criteria(small_checkup=sugar)
    await SmallCheckupCriteria.filter(id=criteria.id).update(basic_graph_type=3)
    await _judged(dispatch, sugar, cycle_months=6)
    await _save_settings(dispatch, sugar, await _default_text(_HIGH, "기본 문구"))
    await CheckupResultEvaluationDoctorNote.create(
        dispatch=dispatch, small_checkup=sugar, doctor_note="의료진만 보는 소견"
    )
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
                # 발송일을 직접 지정해도 저장한 주기 그대로다
                "cycleMonths": 0,
                "guide": {"requiredText": "고친 문구", "additionalText": "금식하고 오세요"},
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


async def test_evaluations_have_only_reviewed_managed_items(client: AsyncClient) -> None:
    dispatch = await _given_dispatch(await create_checkup_center())
    for code, level, review_status in [
        ("CH1", _LOW, _CONFIRMED),
        ("CH2", _HIGH, _PENDING),
        # 확인불가로 닫은 검사
        ("CH3", None, _CONFIRMED),
        ("CH4", _HIGH, _CONFIRMED),
    ]:
        await _judged(dispatch, await create_small_checkup(code=code), level, review_status)
    # 판정 대상에서 빠진 검사
    await SmallCheckup.filter(code="CH4").update(is_evaluation_use=False)
    # 다른 결과의 검토 완료는 섞이지 않는다
    other = await create_checkup_result_dispatch()
    await _judged(other, await SmallCheckup.get(code="CH2"))

    evaluations = await _evaluations(client, dispatch)

    assert [(item["smallCheckupCode"], item["level"]) for item in evaluations] == [("CH1", "LOW")]


async def test_evaluations_are_in_level_then_cycle_order(client: AsyncClient) -> None:
    dispatch = await _given_dispatch(await create_checkup_center())
    for code, level, cycle_months in [
        ("CH1", _LOW, 1),
        ("CH2", _MEDIUM, 6),
        ("CH3", _HIGH, None),
        ("CH4", _HIGH, 3),
        ("CH5", _MEDIUM, 6),
        ("CH6", _HIGH, 0),
        ("CH7", _HIGH, 12),
    ]:
        await _judged(
            dispatch, await create_small_checkup(code=code), level, cycle_months=cycle_months
        )

    evaluations = await _evaluations(client, dispatch)

    # 주기를 모르면 같은 등급의 맨 뒤, 주기가 같으면 판정한 순서다
    assert [(item["smallCheckupCode"], item["cycleMonths"]) for item in evaluations] == [
        ("CH6", 0),
        ("CH4", 3),
        ("CH7", 12),
        ("CH3", None),
        ("CH2", 6),
        ("CH5", 6),
        ("CH1", 1),
    ]


async def test_missing_settings_show_current_standard_without_saving(client: AsyncClient) -> None:
    dispatch = await _given_dispatch(await create_checkup_center())
    center_text, system_text, no_standard = [
        await create_small_checkup(code=code) for code in ("CH1", "CH2", "CH3")
    ]
    await _judged(dispatch, center_text, _HIGH, cycle_months=3)
    await _judged(dispatch, system_text, _HIGH, cycle_months=9)
    await _judged(dispatch, no_standard, _LOW)
    await _default_text(_HIGH, "질환의심 공통 문구")
    await EvaluationCenterDefaultText.create(
        center_id=(await dispatch.checkup_result).center_id,
        small_checkup=center_text,
        level=_HIGH,
        text="병원 문구",
        request_id="request",
    )

    evaluations = await _evaluations(client, dispatch)

    assert [(item["guide"], item["cycleMonths"]) for item in evaluations] == [
        ({"requiredText": "병원 문구", "additionalText": None}, 3),
        ({"requiredText": "질환의심 공통 문구", "additionalText": None}, 9),
        (None, None),
    ]
    assert not await CheckupResultEvaluationGuide.exists()
    assert not await CheckupResultEvaluationFollowup.exists()


async def test_report_reads_one_point_in_time(client: AsyncClient, mocker: MockerFixture) -> None:
    """판정을 읽은 뒤 판정·안내·주기가 바뀌어도 응답은 모두 바꾸기 전 값이다."""
    dispatch = await _given_dispatch(await create_checkup_center())
    small_checkup = await _create_item("CH1", "CA1")
    await _judged(dispatch, small_checkup)
    await _save_settings(dispatch, small_checkup, await _default_text(_HIGH, "기본 문구"))
    # 보고서의 트랜잭션 밖에서 바꾸려고 지금 연결을 쓰는 문맥을 남긴다
    outside = contextvars.copy_context()
    find_guides = EvaluationFollowupRepository.find_guides

    async def change() -> None:
        await CheckupResultEvaluation.all().update(level=_LOW)
        await CheckupResultEvaluationGuide.all().update(required_text="바꾼 문구")
        await CheckupResultEvaluationFollowup.all().update(cycle_months=9)

    async def change_and_find(
        self: EvaluationFollowupRepository, dispatch_id: int
    ) -> dict[int, CheckupResultEvaluationGuide]:
        await asyncio.create_task(change(), context=outside)
        return await find_guides(self, dispatch_id)

    mocker.patch.object(EvaluationFollowupRepository, "find_guides", change_and_find)

    [before] = await _evaluations(client, dispatch)
    [after] = await _evaluations(client, dispatch)

    assert (before["level"], before["guide"]["requiredText"], before["cycleMonths"]) == (
        "HIGH",
        "고친 문구",
        0,
    )
    assert (after["level"], after["guide"]["requiredText"], after["cycleMonths"]) == (
        "LOW",
        "바꾼 문구",
        9,
    )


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
        await _judged(dispatch, small_checkup)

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
async def test_report_opens_in_any_state_and_hides_unclassified(
    client: AsyncClient, state: EvaluationState
) -> None:
    dispatch = await _given_dispatch(await create_checkup_center(), state)
    # 다시 분류하는 동안에는 앞 분류의 검토 완료가 남아 있다
    await _judged(dispatch, await _create_item("CH1", "CA1"))

    evaluations = await _evaluations(client, dispatch)

    classified = {
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_CONFIRM,
        EvaluationState.SENDING,
        EvaluationState.ALL_SENT,
    }
    assert len(evaluations) == (1 if state in classified else 0)
    assert await AccessLog.all().count() == 1


async def test_item_reviewed_after_ai_judged_nothing_is_shown(client: AsyncClient) -> None:
    """AI 가 하나도 판정하지 못한 결과도 의료진이 직접 분류해 확정한 검사는 보인다."""
    dispatch = await _given_dispatch(await create_checkup_center(), EvaluationState.AI_FAILURE)
    await _judged(dispatch, await _create_item("CH1", "CA1"))
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch,
        event_type=EvaluationEventType.CLASSIFY_FAILED,
        detail={"reason": EvaluationClassifyFailReason.ALL_UNRESOLVED},
        request_id="request",
    )

    assert len(await _evaluations(client, dispatch)) == 1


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


async def test_other_center_is_denied(client: AsyncClient) -> None:
    dispatch = await _given_dispatch(await create_checkup_center())
    headers = await _hospital_headers(client, await create_checkup_center())

    response = await _get(client, headers, dispatch.checkup_result_id)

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
