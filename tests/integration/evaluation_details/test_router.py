"""유소견 상세 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pytest_mock import MockerFixture

from app.db.models import (
    AccessLog,
    Account,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    EvaluationCenterDefaultText,
    EvaluationCycle,
    EvaluationDefaultText,
    EvaluationDefaultTextVersion,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from app.lib.timezones import KST, to_kst
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
)
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation_send_schedule,
)
from tests.logins import post_login

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_CONFIRMED = EvaluationReviewStatus.CONFIRMED
_Send = EvaluationItemSendStatus
_State = EvaluationState


@pytest.fixture(autouse=True)
def _today(mocker: MockerFixture) -> None:
    """오늘은 2026-12-30(KST)이다. 검진일은 2026-12-01 이다."""
    clock = mocker.patch("app.evaluation_details.service.datetime")
    clock.now.return_value = datetime(2026, 12, 30, 9, 0, tzinfo=KST)


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluations"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _get(client: AsyncClient, dispatch: CheckupResultDispatch) -> Any:
    """관리자로 연다."""
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    return await _get_with(client, headers, dispatch)


async def _get_with(
    client: AsyncClient, headers: dict[str, str], dispatch: CheckupResultDispatch
) -> Any:
    await register_access_reason(client, headers, dispatch.checkup_result_id)
    response = await client.get(_url(dispatch.checkup_result_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _dispatch(
    state: EvaluationState = _State.AI_SUCCESS, *, checkup_result: CheckupResult | None = None
) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    dispatch.evaluation_state = state
    await dispatch.save()
    return dispatch


async def _checkup(code: str = "CH10", **values: Any) -> SmallCheckup:
    """판정 대상 검사. 기준 주기는 등급마다 정상 12, 경계 6, 질환의심 0개월이다."""
    values = {"evaluation_group": "혈액", "evaluation_group_display_name": "혈액 검사"} | values
    small_checkup = await create_small_checkup(code=code, is_evaluation_use=True, **values)
    for level, months, lead_days in ((_LOW, 12, 45), (_MEDIUM, 6, 14), (_HIGH, 0, 0)):
        await EvaluationCycle.create(
            small_checkup=small_checkup, level=level, cycle_months=months, lead_days=lead_days
        )
    return small_checkup


async def _item(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None = _MEDIUM,
    *,
    ai_ref_unit: str | None = "mg/dL",
    **state: Any,
) -> CheckupResultEvaluation:
    """판정과 검사별 상태 한 줄씩."""
    await CheckupResultEvaluationState.create(
        dispatch=dispatch, small_checkup=small_checkup, **state
    )
    return await CheckupResultEvaluation.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        level=level,
        ai_level=level,
        origin_value="160",
        ai_ref_value="100 미만",
        ai_ref_unit=ai_ref_unit,
    )


async def _default_text(
    text: str,
    *,
    level: EvaluationLevel = _MEDIUM,
    small_checkup: SmallCheckup | None = None,
    version: int = 901,
    is_published: bool = True,
) -> EvaluationDefaultText:
    row, _ = await EvaluationDefaultTextVersion.get_or_create(
        version=version, defaults={"published_at": datetime.now(UTC) if is_published else None}
    )
    return await EvaluationDefaultText.create(
        version=row, small_checkup=small_checkup, level=level, text=text
    )


async def _center_text(
    dispatch: CheckupResultDispatch, small_checkup: SmallCheckup, text: str | None
) -> EvaluationCenterDefaultText:
    return await EvaluationCenterDefaultText.create(
        center_id=(await dispatch.checkup_result).center_id,
        small_checkup=small_checkup,
        level=_MEDIUM,
        text=text,
        request_id="request",
    )


async def _guide(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    default_text: EvaluationDefaultText,
    account: Account | None = None,
) -> CheckupResultEvaluationGuide:
    return await CheckupResultEvaluationGuide.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        applied_default_text=default_text,
        required_text="고친 문구",
        required_text_source=EvaluationRequiredTextSource.CUSTOM,
        additional_text="금식하고 오세요",
        updated_by=account,
    )


async def _followup(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    custom_send_date: date | None = None,
) -> CheckupResultEvaluationFollowup:
    return await CheckupResultEvaluationFollowup.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        cycle_months=3,
        lead_days=14,
        cycle_source=EvaluationCycleSource.SELECTED,
        custom_send_date=custom_send_date,
    )


def _iso(value: datetime) -> str:
    return to_kst(value).isoformat(timespec="seconds")


async def test_get_evaluations_returns_patient_and_confirmed_item(client: AsyncClient) -> None:
    dispatch = await _dispatch(_State.SENDING)
    middle = await create_middle_checkup(
        code="EX1", name="지질", large_checkup=await create_large_checkup(code="CA1", name="혈액")
    )
    small_checkup = await _checkup(name="LDL 콜레스테롤", middle_checkup=middle, unit="mg/dL")
    reviewer = await create_account(account_role=AccountRole.ADMIN)
    reviewed_at = datetime(2026, 12, 20, 1, 0, tzinfo=UTC)
    evaluation = await _item(
        dispatch,
        small_checkup,
        review_status=_CONFIRMED,
        reviewed_at=reviewed_at,
        reviewed_by=reviewer,
        send_status=_Send.SCHEDULED,
        send_date=date(2027, 2, 15),
        send_round=1,
        sent_level=_HIGH,
    )
    await CheckupResultEvaluation.filter(id=evaluation.id).update(ai_level=_HIGH)
    checkup_result = await dispatch.checkup_result
    await create_checkup_result_detail(checkup_result=checkup_result, small_checkup=small_checkup)
    default_text = await _default_text("기본 문구")
    center_text = await _center_text(dispatch, small_checkup, "병원 문구")
    guide = await _guide(dispatch, small_checkup, default_text, reviewer)
    followup = await _followup(dispatch, small_checkup)
    await CheckupResultEvaluationDoctorNote.create(
        dispatch=dispatch, small_checkup=small_checkup, doctor_note="재검 권고"
    )
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    log = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.EVALUATION, state=_State.SENDING
    )
    # 다른 종류 이력은 보지 않는다
    other_log = await CheckupResultDispatchStateLog.create(
        dispatch=dispatch, state_type=DispatchStateType.SEND, state="WAIT"
    )
    await CheckupResultDispatchStateLog.filter(id=other_log.id).update(
        created_at=log.created_at + timedelta(hours=1)
    )

    data = await _get(client, dispatch)

    center = await checkup_result.center
    person = {"id": reviewer.id, "name": reviewer.name}
    assert data == {
        "patient": {
            "id": dispatch.checkup_result_id,
            "targetName": "홍길동",
            "targetBirthday": "1980-01-02",
            "targetGender": 1,
            "targetPhone": "01012345678",
            "centerCode": center.code,
            "centerName": "강남센터",
            "centerTel": "0212345678",
            "isThirdParty": True,
            "checkupDate": "2026-12-01",
            "resvType": "WALK_IN",
            "checkupType": "TOTAL",
            "sendDatePresets": {
                "cycle": [
                    {"cycleMonths": 3, "visitDate": "2027-03-01", "sendDate": "2027-02-15"},
                    {"cycleMonths": 6, "visitDate": "2027-06-01", "sendDate": "2027-05-18"},
                    {"cycleMonths": 9, "visitDate": "2027-09-01", "sendDate": "2027-08-18"},
                    {"cycleMonths": 12, "visitDate": "2027-12-01", "sendDate": "2027-10-17"},
                ],
                "fromToday": [
                    {"key": "TOMORROW", "sendDate": "2026-12-31"},
                    {"key": "TWO_WEEKS", "sendDate": "2027-01-13"},
                    {"key": "ONE_MONTH", "sendDate": "2027-01-30"},
                ],
            },
        },
        "patientState": "SENDING",
        "latestStateChange": {"createdAt": _iso(log.created_at)},
        "items": [
            {
                "id": evaluation.id,
                "smallCheckupCode": "CH10",
                "smallCheckupName": "LDL 콜레스테롤",
                "middleCheckupCode": "EX1",
                "middleCheckupName": "지질",
                "largeCheckupCode": "CA1",
                "largeCheckupName": "혈액",
                "category": {"name": "혈액", "displayName": "혈액 검사"},
                "level": "MEDIUM",
                "aiLevel": "HIGH",
                "originValue": "160",
                "aiRefValue": "100 미만",
                "aiRefUnit": "mg/dL",
                "normalMin": 40,
                "normalMax": 60,
                "reviewStatus": "CONFIRMED",
                "reviewedAt": _iso(reviewed_at),
                "reviewedBy": person,
                "sendStatus": "SCHEDULED",
                "sendDate": "2027-02-15",
                "sendRound": 1,
                "sentLevel": "HIGH",
                "cancelReason": None,
                "doctorNote": "재검 권고",
                "activeScheduleId": schedule.id,
                "guide": {
                    "requiredText": "고친 문구",
                    "requiredTextSource": "CUSTOM",
                    "defaultText": "기본 문구",
                    "defaultTextId": default_text.id,
                    "centerDefaultText": "병원 문구",
                    "centerDefaultTextId": center_text.id,
                    "additionalText": "금식하고 오세요",
                    "updatedAt": _iso(guide.updated_at),
                    "updatedBy": person,
                },
                "followup": {
                    "cycleMonths": 3,
                    "defaultCycleMonths": 6,
                    "visitDate": "2027-03-01",
                    "plannedSendDate": "2027-02-15",
                    "plannedSendDateSource": "SELECTED_CYCLE",
                    "updatedAt": _iso(followup.updated_at),
                },
                "scheduleBlockReason": None,
            }
        ],
    }


async def test_pending_item_shows_preview_instead_of_previous_settings(client: AsyncClient) -> None:
    # 검토 필요로 돌아간 검사에 앞 판정의 설정이 남아 있어도 쓰지 않는다
    dispatch = await _dispatch()
    small_checkup = await _checkup()
    await _item(dispatch, small_checkup)
    default_text = await _default_text("기본 문구")
    await _center_text(dispatch, small_checkup, "옛 병원 문구")
    center_text = await _center_text(dispatch, small_checkup, "병원 문구")
    await _guide(dispatch, small_checkup, default_text)
    await _followup(dispatch, small_checkup, date(2027, 1, 5))

    data = await _get(client, dispatch)

    [item] = data["items"]
    assert item["guide"] == {
        "requiredText": "병원 문구",
        "requiredTextSource": "CENTER_DEFAULT",
        "defaultText": "기본 문구",
        "defaultTextId": default_text.id,
        "centerDefaultText": "병원 문구",
        "centerDefaultTextId": center_text.id,
        "additionalText": None,
        "updatedAt": None,
        "updatedBy": None,
    }
    assert item["followup"] == {
        "cycleMonths": 6,
        "defaultCycleMonths": 6,
        "visitDate": "2027-06-01",
        "plannedSendDate": "2027-05-18",
        "plannedSendDateSource": "DEFAULT_CYCLE",
        "updatedAt": None,
    }
    assert (item["reviewStatus"], item["sendStatus"]) == ("PENDING", "NONE")
    assert item["scheduleBlockReason"] == "NOT_REVIEWED"
    assert data["patientState"] == "REVIEW_REQUIRED"


async def test_guide_uses_latest_published_version_and_released_center_text(
    client: AsyncClient,
) -> None:
    dispatch = await _dispatch()
    small_checkup = await _checkup()
    await _item(dispatch, small_checkup)
    await _default_text("옛 버전", version=901)
    await _default_text("공통 문구", version=902)
    own = await _default_text("전용 문구", version=902, small_checkup=small_checkup)
    await _default_text("쓰기 전", version=903, is_published=False)
    await _center_text(dispatch, small_checkup, "병원 문구")
    released = await _center_text(dispatch, small_checkup, None)
    # 다른 병원의 문구는 쓰지 않는다
    await _center_text(await _dispatch(), small_checkup, "다른 병원 문구")

    guide = (await _get(client, dispatch))["items"][0]["guide"]

    assert (guide["requiredText"], guide["requiredTextSource"]) == ("전용 문구", "DEFAULT")
    assert guide["defaultTextId"] == own.id
    # 해제한 줄의 번호도 준다
    assert (guide["centerDefaultText"], guide["centerDefaultTextId"]) == (None, released.id)


async def test_unresolved_items_have_no_settings(client: AsyncClient) -> None:
    dispatch = await _dispatch()
    await _item(dispatch, await _checkup("CH10"), None)
    await _item(dispatch, await _checkup("CH11"), None, review_status=_CONFIRMED)
    await _default_text("기본 문구")
    # 판정 대상이 아닌 검사는 넣지 않는다
    await _item(dispatch, await create_small_checkup(code="CH12"), _HIGH)

    data = await _get(client, dispatch)

    assert [
        (
            item["smallCheckupCode"],
            item["level"],
            item["reviewStatus"],
            item["guide"],
            item["followup"],
            item["scheduleBlockReason"],
        )
        for item in data["items"]
    ] == [
        ("CH10", None, "PENDING", None, None, "NOT_REVIEWED"),
        ("CH11", None, "CONFIRMED", None, None, "NOT_REVIEWED"),
    ]
    assert data["patientState"] == "REVIEW_REQUIRED"


async def test_closed_unresolved_item_does_not_require_review(client: AsyncClient) -> None:
    # 확인불가로 닫은 검사는 남은 검토로 세지 않는다
    dispatch = await _dispatch(_State.AI_CONFIRM)
    await _item(dispatch, await _checkup("CH10"), review_status=_CONFIRMED)
    await _item(dispatch, await _checkup("CH11"), None, review_status=_CONFIRMED)

    data = await _get(client, dispatch)

    assert data["patientState"] == "UNSCHEDULED"


@pytest.mark.parametrize(
    ("ai_ref_unit", "unit", "shown_unit", "normal_min"),
    [
        ("mg/dL", "mg/dL", "mg/dL", 40),
        (None, "mg/dL", "mg/dL", 40),
        ("kg/m2", "", "kg/m2", 40),
        (None, "", None, 40),
        # 정상 범위는 소분류 단위로 적은 값이다
        ("mmol/L", "mg/dL", "mmol/L", None),
    ],
)
async def test_normal_range_follows_unit(
    client: AsyncClient,
    ai_ref_unit: str | None,
    unit: str,
    shown_unit: str | None,
    normal_min: float | None,
) -> None:
    dispatch = await _dispatch()
    small_checkup = await _checkup(unit=unit)
    await _item(dispatch, small_checkup, ai_ref_unit=ai_ref_unit)
    await create_checkup_result_detail(
        checkup_result=await dispatch.checkup_result, small_checkup=small_checkup
    )

    [item] = (await _get(client, dispatch))["items"]

    assert (item["aiRefUnit"], item["normalMin"]) == (shown_unit, normal_min)


async def test_normal_range_uses_gender_and_is_empty_without_criteria(client: AsyncClient) -> None:
    checkup_result = await create_checkup_result()
    checkup_result.target_gender = 2
    await checkup_result.save()
    dispatch = await _dispatch(checkup_result=checkup_result)
    with_criteria, without = await _checkup("CH10"), await _checkup("CH11")
    await _item(dispatch, with_criteria)
    await _item(dispatch, without)
    await create_checkup_result_detail(checkup_result=checkup_result, small_checkup=with_criteria)

    items = (await _get(client, dispatch))["items"]

    assert [(item["normalMin"], item["normalMax"]) for item in items] == [(50, 70), (None, None)]


async def test_schedule_block_reasons(client: AsyncClient) -> None:
    dispatch = await _dispatch(_State.SENDING)
    codes = ["CH10", "CH11", "CH12", "CH13", "CH14"]
    sent, resend, claimed, expired, today = [await _checkup(code) for code in codes]
    reviewed: dict[str, Any] = {"review_status": _CONFIRMED}
    await _item(dispatch, sent, send_status=_Send.SENT, sent_level=_MEDIUM, **reviewed)
    # 판정이 달라졌으면 다시 보낼 수 있다
    await _item(dispatch, resend, send_status=_Send.SENT, sent_level=_HIGH, **reviewed)
    for small_checkup in (claimed, expired, today):
        await _item(dispatch, small_checkup, **reviewed)
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=claimed
    )
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        claimed_at=datetime.now(UTC)
    )
    await _followup(dispatch, expired, date(2026, 12, 29))
    # 운영이 아니면 오늘도 고를 수 있다
    await _followup(dispatch, today, date(2026, 12, 30))

    items = (await _get(client, dispatch))["items"]

    assert [item["scheduleBlockReason"] for item in items] == [
        "ALREADY_SENT",
        None,
        "SEND_RESULT_PENDING",
        "DATE_RESELECT_REQUIRED",
        None,
    ]
    # 직접 지정한 날은 지났어도 그대로 보인다
    assert items[3]["followup"]["plannedSendDate"] == "2026-12-29"
    assert items[3]["followup"]["plannedSendDateSource"] == "CUSTOM"


async def test_schedule_before_reclassification_is_not_active(client: AsyncClient) -> None:
    dispatch = await _dispatch()
    canceled, claimed = await _checkup("CH10"), await _checkup("CH11")
    for small_checkup in (canceled, claimed):
        await _item(dispatch, small_checkup, review_status=_CONFIRMED)
        await create_checkup_result_evaluation_send_schedule(
            dispatch=dispatch, small_checkup=small_checkup
        )
    await CheckupResultEvaluationSendSchedule.filter(small_checkup_id=claimed.id).update(
        claimed_at=datetime.now(UTC)
    )
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch, event_type=EvaluationEventType.CLASSIFIED, request_id="classified"
    )
    # 지금 분류의 예약이 끝났으면 예약 중이 아니다
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=canceled, status=EvaluationSendStatus.CANCEL
    )

    items = (await _get(client, dispatch))["items"]

    assert [item["activeScheduleId"] for item in items] == [None, None]
    # 다시 분류하기 전에 집은 예약도 결과가 나올 때까지 새 예약을 막는다
    assert [item["scheduleBlockReason"] for item in items] == [None, "SEND_RESULT_PENDING"]


@pytest.mark.parametrize(
    ("state", "fail_reason", "patient_state", "item_count"),
    [
        (_State.REGISTERED, None, "REGISTERED", 0),
        (_State.AI_PROCESSING, None, "CLASSIFYING", 0),
        # 처리에 실패한 결과에 남은 판정은 지금 검사값으로 낸 것이 아니다
        (_State.AI_FAILURE, "PROCESSING_FAILED", "CLASSIFY_FAILED", 0),
        (_State.AI_FAILURE, "ALL_UNRESOLVED", "CLASSIFY_FAILED", 1),
        (_State.AI_SUCCESS, None, "REVIEW_REQUIRED", 1),
    ],
)
async def test_items_are_shown_only_after_classification(
    client: AsyncClient,
    state: EvaluationState,
    fail_reason: str | None,
    patient_state: str,
    item_count: int,
) -> None:
    dispatch = await _dispatch(state)
    small_checkup = await _checkup()
    await _item(dispatch, small_checkup, None)
    await create_checkup_result_detail(
        checkup_result=await dispatch.checkup_result, small_checkup=small_checkup
    )
    if fail_reason is not None:
        await CheckupResultEvaluationEvent.create(
            dispatch=dispatch,
            event_type=EvaluationEventType.CLASSIFY_FAILED,
            request_id="failed",
            detail={"reason": fail_reason},
        )

    data = await _get(client, dispatch)

    assert (data["patientState"], len(data["items"])) == (patient_state, item_count)


@pytest.mark.parametrize(
    ("state", "patient_state"),
    [
        (_State.REGISTERED, "REGISTERED"),
        (_State.AI_PROCESSING, "NO_FINDINGS"),
        (_State.AI_FAILURE, "NO_FINDINGS"),
        (_State.AI_SUCCESS, "NO_FINDINGS"),
    ],
)
async def test_result_without_target_items(
    client: AsyncClient, state: EvaluationState, patient_state: str
) -> None:
    dispatch = await _dispatch(state)
    await create_checkup_result_detail(checkup_result=await dispatch.checkup_result)

    data = await _get(client, dispatch)

    assert (data["patientState"], data["items"], data["latestStateChange"]) == (
        patient_state,
        [],
        None,
    )


@pytest.mark.parametrize(
    ("scope", "is_same_group_visible"),
    [(CenterAccessScope.CENTER, False), (CenterAccessScope.CENTER_GROUP, True)],
)
async def test_hospital_user_sees_only_changers_of_accessible_centers(
    client: AsyncClient, scope: CenterAccessScope, is_same_group_visible: bool
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=scope)
    same_group = await create_checkup_center(group=group)
    other = await create_checkup_center()
    viewer, teammate, colleague, outsider = [
        await create_account(account_role=AccountRole.USER, center_id=center.id)
        for center in (own, own, same_group, other)
    ]
    admin = await create_account(account_role=AccountRole.ADMIN)
    dispatch = await _dispatch(checkup_result=await create_checkup_result(center=own))
    default_text = await _default_text("기본 문구")
    people = [teammate, colleague, outsider, admin]
    for index, person in enumerate(people):
        small_checkup = await _checkup(f"CH1{index}")
        await _item(dispatch, small_checkup, review_status=_CONFIRMED, reviewed_by=person)
        await _guide(dispatch, small_checkup, default_text, person)

    data = await _get_with(client, await _headers(client, viewer), dispatch)

    visible = [teammate, colleague if is_same_group_visible else None, None, None]
    expected = [person and {"id": person.id, "name": person.name} for person in visible]
    assert [item["reviewedBy"] for item in data["items"]] == expected
    assert [item["guide"]["updatedBy"] for item in data["items"]] == expected


async def test_get_evaluations_records_view_access_log(client: AsyncClient) -> None:
    dispatch = await _dispatch()
    account = await create_account(account_role=AccountRole.ADMIN)
    headers = {**await _headers(client, account), "User-Agent": "Chrome/1"}

    await _get_with(client, headers, dispatch)

    saved = await AccessLog.get()
    assert (saved.account_id, saved.action, saved.checkup_result_id, saved.user_agent) == (
        account.id,
        AccessAction.VIEW,
        dispatch.checkup_result_id,
        "Chrome/1",
    )


async def test_get_evaluations_admin_without_reason_returns_403(client: AsyncClient) -> None:
    dispatch = await _dispatch()
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await client.get(_url(dispatch.checkup_result_id), headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"


async def test_get_evaluations_other_center_returns_403(client: AsyncClient) -> None:
    own = await create_checkup_center()
    dispatch = await _dispatch()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await client.get(
        _url(dispatch.checkup_result_id), headers=await _headers(client, account)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert await AccessLog.all().count() == 0


async def test_get_evaluations_unknown_result_returns_404(client: AsyncClient) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))

    response = await client.get(_url(999999), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert await AccessLog.all().count() == 0


async def test_get_evaluations_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_url(1))

    assert response.status_code == 401
