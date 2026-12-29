"""유소견 검사별 확정·판정 변경 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from pytest_mock import MockerFixture

from app.db.models import (
    Account,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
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
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationClassifyFailReason,
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluations.repository import EvaluationRepository
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation_send_schedule,
)
from tests.logins import post_login

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_PENDING, _CONFIRMED = EvaluationReviewStatus.PENDING, EvaluationReviewStatus.CONFIRMED
_Send = EvaluationItemSendStatus
_State = EvaluationState
_Event = EvaluationEventType
_Source = EvaluationRequiredTextSource


@pytest.fixture
async def admin() -> Account:
    return await create_account(account_role=AccountRole.ADMIN)


@pytest.fixture
async def headers(client: AsyncClient, admin: Account) -> dict[str, str]:
    return await _login(client, admin)


@pytest.fixture(autouse=True)
async def texts() -> dict[EvaluationLevel, EvaluationDefaultText]:
    """등급마다 공통 문구 하나."""
    version = await EvaluationDefaultTextVersion.create(version=901, published_at=datetime.now(UTC))
    return {
        level: await EvaluationDefaultText.create(
            version=version, level=level, text=f"{level} 문구"
        )
        for level in EvaluationLevel
    }


async def _login(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/evaluations/review"


async def _dispatch(
    state: EvaluationState = _State.AI_SUCCESS, *, checkup_result: CheckupResult | None = None
) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    dispatch.evaluation_state = state
    await dispatch.save()
    return dispatch


async def _checkup(name: str = "LDL", **values: Any) -> SmallCheckup:
    """판정 대상 검사. 기준 주기는 등급마다 정상 12, 경계 6, 질환의심 0개월이다."""
    small_checkup = await create_small_checkup(name=name, **({"is_evaluation_use": True} | values))
    for level, months, lead_days in ((_LOW, 12, 45), (_MEDIUM, 6, 14), (_HIGH, 0, 0)):
        await EvaluationCycle.create(
            small_checkup=small_checkup, level=level, cycle_months=months, lead_days=lead_days
        )
    return small_checkup


async def _item(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None = _MEDIUM,
    **state: Any,
) -> CheckupResultEvaluation:
    """판정과 검사별 상태 한 줄씩."""
    await CheckupResultEvaluationState.create(
        dispatch=dispatch, small_checkup=small_checkup, **state
    )
    return await CheckupResultEvaluation.create(
        dispatch=dispatch, small_checkup=small_checkup, level=level, ai_level=level
    )


async def _settings(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    default_text: EvaluationDefaultText,
    source: EvaluationRequiredTextSource = _Source.DEFAULT,
) -> None:
    """확정한 안내와, 병원이 고친 추적 설정."""
    await CheckupResultEvaluationGuide.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        applied_default_text=default_text,
        required_text="앞 문구",
        required_text_source=source,
        additional_text="금식하고 오세요",
    )
    await CheckupResultEvaluationFollowup.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        cycle_months=3,
        lead_days=14,
        cycle_source=EvaluationCycleSource.SELECTED,
        custom_send_date=date(2027, 3, 2),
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


def _body(
    evaluation: CheckupResultEvaluation, level: EvaluationLevel | None, **values: Any
) -> dict[str, Any]:
    return {
        "evaluationId": evaluation.id,
        "currentLevel": evaluation.level,
        "level": level,
    } | values


async def _review(
    client: AsyncClient,
    headers: dict[str, str],
    dispatch: CheckupResultDispatch,
    *items: dict[str, Any],
) -> Any:
    response = await client.post(
        _url(dispatch.checkup_result_id), headers=headers, json={"items": list(items)}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


async def _logs(dispatch: CheckupResultDispatch) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch.id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def _events(
    dispatch: CheckupResultDispatch,
) -> list[tuple[EvaluationEventType, int | None, dict[str, Any]]]:
    """이벤트. 모두 같은 요청 번호로 남았는지도 본다."""
    events = await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id).order_by("id")
    assert len({event.request_id for event in events}) <= 1
    return [(event.event_type, event.small_checkup_id, event.detail) for event in events]


async def _state(evaluation: CheckupResultEvaluation) -> CheckupResultEvaluationState:
    return await CheckupResultEvaluationState.get(
        dispatch_id=evaluation.dispatch_id, small_checkup_id=evaluation.small_checkup_id
    )


async def _saved_level(evaluation: CheckupResultEvaluation) -> EvaluationLevel | None:
    return (await CheckupResultEvaluation.get(id=evaluation.id)).level


async def _snapshot(dispatch: CheckupResultDispatch) -> list[list[dict[str, Any]]]:
    """이 결과에 딸린 줄 전부. 거절한 요청이 아무것도 바꾸지 않았는지 볼 때 쓴다."""
    return [
        await CheckupResultDispatch.filter(id=dispatch.id).values(),
        *[
            await model.filter(dispatch_id=dispatch.id).order_by("id").values()
            for model in (
                CheckupResultEvaluation,
                CheckupResultEvaluationState,
                CheckupResultEvaluationEvent,
                CheckupResultEvaluationGuide,
                CheckupResultEvaluationFollowup,
                CheckupResultEvaluationSendSchedule,
                CheckupResultDispatchStateLog,
            )
        ],
    ]


async def test_review_confirms_items_and_saves_settings(
    client: AsyncClient,
    headers: dict[str, str],
    admin: Account,
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    first, second = await _checkup("LDL"), await _checkup("혈당")
    kept = await _item(dispatch, first, _MEDIUM)
    changed = await _item(dispatch, second, _MEDIUM)
    center_text = await _center_text(dispatch, first, "병원 문구")

    items = await _review(client, headers, dispatch, _body(kept, _MEDIUM), _body(changed, _HIGH))

    assert (await _saved_level(kept), await _saved_level(changed)) == (_MEDIUM, _HIGH)
    for evaluation in (kept, changed):
        state = await _state(evaluation)
        assert (state.review_status, state.reviewed_by_id) == (_CONFIRMED, admin.id)
        assert state.reviewed_at is not None
    guides = await CheckupResultEvaluationGuide.filter(dispatch_id=dispatch.id).order_by("id")
    assert [
        (
            guide.small_checkup_id,
            guide.applied_default_text_id,
            guide.applied_center_default_text_id,
            guide.required_text,
            guide.required_text_source,
            guide.updated_by_id,
        )
        for guide in guides
    ] == [
        (first.id, texts[_MEDIUM].id, center_text.id, "병원 문구", "CENTER_DEFAULT", admin.id),
        (second.id, texts[_HIGH].id, None, "HIGH 문구", "DEFAULT", admin.id),
    ]
    followups = await CheckupResultEvaluationFollowup.filter(dispatch_id=dispatch.id).order_by("id")
    assert [
        (row.small_checkup_id, row.cycle_months, row.lead_days, row.cycle_source, row.updated_by_id)
        for row in followups
    ] == [(first.id, 6, 14, "DEFAULT", admin.id), (second.id, 0, 0, "DEFAULT", admin.id)]
    # 처음 저장한 안내와 추적 설정은 바뀐 것이 아니라 이벤트를 남기지 않는다
    assert await _events(dispatch) == [
        (_Event.REVIEWED, first.id, {"level": "MEDIUM"}),
        (_Event.REVIEWED, second.id, {"level": "HIGH"}),
        (_Event.JUDGMENT_CHANGED, second.id, {"from_level": "MEDIUM", "to_level": "HIGH"}),
    ]
    assert set(
        await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id).values_list(
            "account_id", flat=True
        )
    ) == {admin.id}
    assert await _logs(dispatch) == [("AI_CONFIRM", admin.id)]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.evaluation_state, saved.account_id) == (_State.AI_CONFIRM, None)
    assert saved.evaluation_edited_at is not None

    # 응답은 상세의 검사와 같다
    await register_access_reason(client, headers, dispatch.checkup_result_id)
    detail = await client.get(
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluations", headers=headers
    )
    assert items == detail.json()["data"]["items"]


async def test_review_some_items_keeps_state_and_returns_only_them(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    reviewed = await _item(dispatch, await _checkup())
    left = await _item(dispatch, await _checkup())

    items = await _review(client, headers, dispatch, _body(reviewed, _MEDIUM))

    assert [item["id"] for item in items] == [reviewed.id]
    assert (await _state(left)).review_status == _PENDING
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == _State.AI_SUCCESS
    assert await _logs(dispatch) == []


async def test_review_last_item_ignores_unclassified_and_unmanaged_items(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch, await _checkup())
    await _item(dispatch, await _checkup(), None)
    await _item(dispatch, await _checkup(is_evaluation_use=False))

    await _review(client, headers, dispatch, _body(evaluation, _MEDIUM))

    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == _State.AI_CONFIRM


async def test_review_last_item_follows_earlier_schedules(
    client: AsyncClient, headers: dict[str, str], admin: Account
) -> None:
    # 검사 하나를 먼저 확정하고 예약해 두었다
    dispatch = await _dispatch()
    scheduled = await _checkup()
    await _item(dispatch, scheduled, review_status=_CONFIRMED, send_status=_Send.SCHEDULED)
    await create_checkup_result_evaluation_send_schedule(dispatch=dispatch, small_checkup=scheduled)
    evaluation = await _item(dispatch, await _checkup())

    await _review(client, headers, dispatch, _body(evaluation, _MEDIUM))

    assert await _logs(dispatch) == [("AI_CONFIRM", admin.id), ("SENDING", admin.id)]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert saved.evaluation_state == _State.SENDING


async def test_change_level_cancels_schedule_and_resets_settings(
    client: AsyncClient,
    headers: dict[str, str],
    admin: Account,
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch(_State.SENDING)
    send_date = date(2027, 2, 15)
    scheduled: dict[str, Any] = {
        "review_status": _CONFIRMED,
        "send_status": _Send.SCHEDULED,
        "send_date": send_date,
    }
    small_checkup, other_checkup = await _checkup(), await _checkup()
    evaluation = await _item(dispatch, small_checkup, **scheduled)
    other = await _item(dispatch, other_checkup, **scheduled)
    await _settings(dispatch, small_checkup, texts[_MEDIUM])
    await _settings(dispatch, other_checkup, texts[_MEDIUM])
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, send_date=send_date
    )
    other_schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=other_checkup, send_date=send_date
    )

    [item] = await _review(
        client, headers, dispatch, _body(evaluation, _LOW, currentActiveScheduleId=schedule.id)
    )

    assert (item["level"], item["sendStatus"], item["cancelReason"], item["activeScheduleId"]) == (
        "LOW",
        "NONE",
        "JUDGMENT_CHANGE",
        None,
    )
    guide = await CheckupResultEvaluationGuide.get(
        dispatch_id=dispatch.id, small_checkup_id=small_checkup.id
    )
    # 추가 안내는 남는다
    assert (
        guide.applied_default_text_id,
        guide.required_text,
        guide.additional_text,
        guide.updated_by_id,
    ) == (texts[_LOW].id, "LOW 문구", "금식하고 오세요", admin.id)
    followup = await CheckupResultEvaluationFollowup.get(
        dispatch_id=dispatch.id, small_checkup_id=small_checkup.id
    )
    assert (
        followup.cycle_months,
        followup.lead_days,
        followup.cycle_source,
        followup.custom_send_date,
        followup.updated_by_id,
    ) == (12, 45, "DEFAULT", None, admin.id)
    assert await _events(dispatch) == [
        (_Event.JUDGMENT_CHANGED, small_checkup.id, {"from_level": "MEDIUM", "to_level": "LOW"}),
        (
            _Event.REQUIRED_TEXT_CHANGED,
            small_checkup.id,
            {
                "from": {
                    "default_text_id": texts[_MEDIUM].id,
                    "center_default_text_id": None,
                    "required_text_source": "DEFAULT",
                },
                "to": {
                    "default_text_id": texts[_LOW].id,
                    "center_default_text_id": None,
                    "required_text_source": "DEFAULT",
                },
            },
        ),
        (
            _Event.FOLLOWUP_CHANGED,
            small_checkup.id,
            {
                "from": {
                    "cycle_months": 3,
                    "lead_days": 14,
                    "cycle_source": "SELECTED",
                    "custom_send_date": "2027-03-02",
                },
                "to": {
                    "cycle_months": 12,
                    "lead_days": 45,
                    "cycle_source": "DEFAULT",
                    "custom_send_date": None,
                },
            },
        ),
        (
            _Event.CANCELED,
            small_checkup.id,
            {"send_date": "2027-02-15", "reason": "JUDGMENT_CHANGE"},
        ),
    ]
    # 다른 검사의 예약과 설정은 그대로다
    schedules = await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id).order_by(
        "id"
    )
    assert [(row.id, row.status) for row in schedules] == [
        (schedule.id, EvaluationSendStatus.CANCEL),
        (other_schedule.id, EvaluationSendStatus.RESERVED),
    ]
    assert (await _state(other)).send_status == _Send.SCHEDULED
    other_followup = await CheckupResultEvaluationFollowup.get(
        dispatch_id=dispatch.id, small_checkup_id=other_checkup.id
    )
    assert other_followup.cycle_months == 3
    # 발송 관리를 시작한 수검자는 예약을 모두 취소해도 발송 중이다
    assert await _logs(dispatch) == []


async def test_change_level_after_all_sent_returns_to_sending_when_schedule_is_cancelled(
    client: AsyncClient, headers: dict[str, str], admin: Account
) -> None:
    dispatch = await _dispatch(_State.ALL_SENT)
    small_checkup = await _checkup()
    evaluation = await _item(
        dispatch, small_checkup, review_status=_CONFIRMED, send_status=_Send.SCHEDULED
    )
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )

    await _review(client, headers, dispatch, _body(evaluation, _HIGH))

    assert await _logs(dispatch) == [("SENDING", admin.id)]


async def test_change_level_of_sent_item_keeps_send_record(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch(_State.ALL_SENT)
    small_checkup = await _checkup()
    evaluation = await _item(
        dispatch,
        small_checkup,
        review_status=_CONFIRMED,
        send_status=_Send.SENT,
        send_round=1,
        sent_level=_MEDIUM,
    )
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup, status=EvaluationSendStatus.SUCCESS
    )

    [item] = await _review(client, headers, dispatch, _body(evaluation, _HIGH))

    # 보낸 판정과 달라져 다시 예약할 수 있다
    assert (item["sendStatus"], item["sentLevel"], item["scheduleBlockReason"]) == (
        "SENT",
        "MEDIUM",
        None,
    )
    assert await _logs(dispatch) == []


async def test_change_level_keeps_custom_text(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch(_State.AI_CONFIRM)
    small_checkup = await _checkup()
    evaluation = await _item(dispatch, small_checkup, review_status=_CONFIRMED)
    await _settings(dispatch, small_checkup, texts[_MEDIUM], _Source.CUSTOM)

    [item] = await _review(client, headers, dispatch, _body(evaluation, _HIGH))

    assert (item["guide"]["requiredText"], item["guide"]["additionalText"]) == (
        "앞 문구",
        "금식하고 오세요",
    )
    assert [event[0] for event in await _events(dispatch)] == [
        _Event.JUDGMENT_CHANGED,
        _Event.FOLLOWUP_CHANGED,
    ]


async def _all_unresolved_dispatch() -> CheckupResultDispatch:
    """AI 가 모든 검사를 판정하지 못한 분류실패."""
    dispatch = await _dispatch(_State.AI_FAILURE)
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch,
        event_type=_Event.CLASSIFY_FAILED,
        request_id="classify",
        detail={"reason": EvaluationClassifyFailReason.ALL_UNRESOLVED},
    )
    return dispatch


async def _review_events(dispatch: CheckupResultDispatch) -> list[dict[str, Any]]:
    events = await CheckupResultEvaluationEvent.filter(
        dispatch_id=dispatch.id, event_type=_Event.REVIEWED
    ).order_by("id")
    return [event.detail for event in events]


async def test_close_as_undeterminable_then_classify(
    client: AsyncClient, headers: dict[str, str], admin: Account
) -> None:
    dispatch = await _all_unresolved_dispatch()
    evaluation = await _item(dispatch, await _checkup(), None)

    [closed] = await _review(client, headers, dispatch, _body(evaluation, None))

    assert (closed["level"], closed["reviewStatus"], closed["guide"], closed["followup"]) == (
        None,
        "CONFIRMED",
        None,
        None,
    )
    assert not await CheckupResultEvaluationGuide.exists(dispatch_id=dispatch.id)
    assert not await CheckupResultEvaluationFollowup.exists(dispatch_id=dispatch.id)
    # 확인불가는 유소견 상태를 바꾸지 않는다
    assert await _logs(dispatch) == []

    [classified] = await _review(client, headers, dispatch, _body(evaluation, _HIGH))

    assert (classified["level"], classified["aiLevel"]) == ("HIGH", None)
    assert classified["guide"]["requiredText"] == "HIGH 문구"
    assert await _logs(dispatch) == [("AI_CONFIRM", admin.id)]
    assert await _review_events(dispatch) == [
        {"from_level": None, "level": None},
        {"from_level": None, "level": "HIGH"},
    ]


@pytest.mark.parametrize(
    ("state", "stored", "body", "reason"),
    [
        # 다른 사람이 먼저 경계로 바꿨다
        ({}, _MEDIUM, {"currentLevel": "HIGH", "level": "HIGH"}, "LEVEL_CHANGED"),
        ({"review_status": _CONFIRMED}, _MEDIUM, {"level": "MEDIUM"}, "ALREADY_REVIEWED"),
        ({"review_status": _CONFIRMED}, None, {"level": None}, "ALREADY_REVIEWED"),
        ({}, _MEDIUM, {"level": None}, "LEVEL_EXISTS"),
        ({}, _MEDIUM, {"level": "HIGH", "currentActiveScheduleId": 999999}, "SCHEDULE_CHANGED"),
        ({}, _MEDIUM, {"level": "MEDIUM", "currentDefaultTextId": 999999}, "GUIDE_TEXT_CHANGED"),
        ({}, _MEDIUM, {"level": "MEDIUM", "currentDefaultTextId": None}, "GUIDE_TEXT_CHANGED"),
        (
            {},
            _MEDIUM,
            {"level": "MEDIUM", "currentCenterDefaultTextId": 999999},
            "GUIDE_TEXT_CHANGED",
        ),
    ],
)
async def test_review_rejects_and_changes_nothing(
    client: AsyncClient,
    headers: dict[str, str],
    state: dict[str, Any],
    stored: EvaluationLevel | None,
    body: dict[str, Any],
    reason: str,
) -> None:
    dispatch = await _dispatch()
    good = await _item(dispatch, await _checkup("혈당"))
    bad = await _item(dispatch, await _checkup("LDL"), stored, **state)
    before = await _snapshot(dispatch)

    response = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(good, _HIGH), _body(bad, None) | body]},
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_REVIEW_REJECTED",
        [{"evaluationId": bad.id, "reason": reason}],
    )
    assert error["message"].startswith("LDL: ")
    assert await _snapshot(dispatch) == before


async def test_review_without_state_or_standard_is_rejected(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    without_state = await CheckupResultEvaluation.create(
        dispatch=dispatch, small_checkup=await _checkup(), level=_LOW
    )
    without_cycle = await _item(dispatch, await create_small_checkup(is_evaluation_use=True), _LOW)

    responses = [
        await client.post(
            _url(dispatch.checkup_result_id), headers=headers, json={"items": [_body(row, _LOW)]}
        )
        for row in (without_state, without_cycle)
    ]

    assert [response.status_code for response in responses] == [409, 409]
    assert [response.json()["error"]["details"][0]["reason"] for response in responses] == [
        "STATE_NOT_READY",
        "STANDARD_MISSING",
    ]


async def test_review_without_default_text_is_rejected(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch, await _checkup())
    await EvaluationDefaultText.filter(level=_MEDIUM).delete()

    response = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(evaluation, _MEDIUM)]},
    )

    assert response.json()["error"]["details"][0]["reason"] == "STANDARD_MISSING"


async def test_claimed_schedule_blocks_only_level_change(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    small_checkup = await _checkup()
    evaluation = await _item(dispatch, small_checkup)
    schedule = await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    # 다시 분류하기 전에 집은 예약도 이미 나갔을 수 있다
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        claimed_at=datetime.now(UTC), created_at=datetime.now(UTC) - timedelta(days=1)
    )
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch, event_type=_Event.CLASSIFIED, request_id="classify"
    )

    changed = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(evaluation, _HIGH, currentActiveScheduleId=None)]},
    )
    same = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(evaluation, _MEDIUM)]},
    )

    assert changed.status_code == 409
    assert changed.json()["error"]["details"][0]["reason"] == "SEND_RESULT_PENDING"
    assert same.status_code == 200


async def test_schedule_claimed_while_reviewing_rolls_back(
    client: AsyncClient, headers: dict[str, str], mocker: MockerFixture
) -> None:
    dispatch = await _dispatch(_State.SENDING)
    small_checkup = await _checkup()
    evaluation = await _item(
        dispatch, small_checkup, review_status=_CONFIRMED, send_status=_Send.SCHEDULED
    )
    await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch, small_checkup=small_checkup
    )
    before = await _snapshot(dispatch)
    mocker.patch.object(EvaluationRepository, "cancel_send_schedule", return_value=False)

    response = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(evaluation, _HIGH)]},
    )

    assert response.status_code == 409
    assert response.json()["error"]["details"][0]["reason"] == "SEND_RESULT_PENDING"
    assert await _snapshot(dispatch) == before


async def test_review_compares_text_not_id(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    small_checkup = await _checkup()
    evaluation = await _item(dispatch, small_checkup)
    seen_center = await _center_text(dispatch, small_checkup, "병원 문구")
    # 화면을 연 뒤 새 버전과 새 줄이 생겼지만 내용은 같다
    version = await EvaluationDefaultTextVersion.create(version=902, published_at=datetime.now(UTC))
    await EvaluationDefaultText.create(version=version, level=_MEDIUM, text="MEDIUM 문구")
    latest = await _center_text(dispatch, small_checkup, "병원 문구")

    await _review(
        client,
        headers,
        dispatch,
        _body(
            evaluation,
            _MEDIUM,
            currentDefaultTextId=texts[_MEDIUM].id,
            currentCenterDefaultTextId=seen_center.id,
        ),
    )

    guide = await CheckupResultEvaluationGuide.get(dispatch_id=dispatch.id)
    assert guide.applied_center_default_text_id == latest.id


async def test_review_rejects_text_of_other_level_checkup_or_center(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    small_checkup = await _checkup()
    evaluation = await _item(dispatch, small_checkup)
    await _center_text(dispatch, small_checkup, "병원 문구")
    other_center = await _center_text(await _dispatch(), small_checkup, "병원 문구")
    other_checkup = await _center_text(dispatch, await _checkup(), "병원 문구")
    draft = await EvaluationDefaultText.create(
        version=await EvaluationDefaultTextVersion.create(version=903),
        level=_MEDIUM,
        text="MEDIUM 문구",
    )
    await EvaluationDefaultText.filter(id=texts[_LOW].id).update(text="MEDIUM 문구")

    for seen in (
        {"currentDefaultTextId": texts[_LOW].id},
        {"currentDefaultTextId": draft.id},
        {"currentCenterDefaultTextId": other_center.id},
        {"currentCenterDefaultTextId": other_checkup.id},
        {"currentCenterDefaultTextId": None},
    ):
        response = await client.post(
            _url(dispatch.checkup_result_id),
            headers=headers,
            json={"items": [_body(evaluation, _MEDIUM, **seen)]},
        )
        assert response.status_code == 409, seen
        assert response.json()["error"]["details"][0]["reason"] == "GUIDE_TEXT_CHANGED"


@pytest.mark.parametrize("state", [_State.REGISTERED, _State.AI_PROCESSING, _State.AI_FAILURE])
async def test_review_before_classification_returns_409(
    client: AsyncClient, headers: dict[str, str], state: EvaluationState
) -> None:
    dispatch = await _dispatch(state)
    evaluation = await _item(dispatch, await _checkup())

    response = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(evaluation, _MEDIUM)]},
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_NOT_CONFIRMABLE",
        [{"evaluationState": state.value}],
    )


async def test_review_unknown_evaluations_returns_404(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    known = await _item(dispatch, await _checkup())
    of_other = await _item(await _dispatch(), await _checkup())
    unmanaged = await _item(dispatch, await _checkup(is_evaluation_use=False))

    response = await client.post(
        _url(dispatch.checkup_result_id),
        headers=headers,
        json={"items": [_body(row, _MEDIUM) for row in (known, of_other, unmanaged)]},
    )

    assert response.status_code == 404
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_NOT_FOUND",
        [{"evaluationId": of_other.id}, {"evaluationId": unmanaged.id}],
    )
    assert (await _state(known)).review_status == _PENDING


async def test_review_checks_center_scope(client: AsyncClient) -> None:
    own = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=own.id)
    headers = await _login(client, user)
    dispatch = await _dispatch(checkup_result=await create_checkup_result(center=own))
    evaluation = await _item(dispatch, await _checkup())
    other = await _dispatch()
    other_evaluation = await _item(other, await _checkup())

    await _review(client, headers, dispatch, _body(evaluation, _MEDIUM))
    denied = await client.post(
        _url(other.checkup_result_id),
        headers=headers,
        json={"items": [_body(other_evaluation, _MEDIUM)]},
    )

    # 번호가 맞는지는 볼 수 있는 결과에만 알려 준다
    unknown = await client.post(
        _url(other.checkup_result_id),
        headers=headers,
        json={"items": [_body(evaluation, _MEDIUM)]},
    )

    assert (denied.status_code, unknown.status_code) == (403, 403)
    assert denied.json()["error"]["code"] == "CENTER_ACCESS_DENIED"
    assert (await _state(other_evaluation)).review_status == _PENDING


async def test_review_unknown_result_returns_404(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.post(
        _url(999999),
        headers=headers,
        json={"items": [{"evaluationId": 1, "currentLevel": None, "level": None}]},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"evaluationId": 1, "currentLevel": "LOW", "level": "LOW"}] * 2,
        # 화면이 본 판정과 확정할 판정은 null 이어도 꼭 보낸다
        [{"evaluationId": 1, "level": "LOW"}],
        [{"evaluationId": 1, "currentLevel": "LOW"}],
        [{"evaluationId": 1, "currentLevel": "LOW", "level": "3"}],
    ],
)
async def test_review_invalid_body_returns_400(
    client: AsyncClient, headers: dict[str, str], items: list[dict[str, Any]]
) -> None:
    response = await client.post(_url(1), headers=headers, json={"items": items})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_review_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(_url(1), json={"items": []})

    assert response.status_code == 401
