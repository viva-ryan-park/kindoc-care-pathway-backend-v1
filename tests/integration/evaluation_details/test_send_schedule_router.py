"""유소견 발송일 지정·변경 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from pytest_mock import MockerFixture

from app.db.models import (
    Account,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    EvaluationCycle,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendDateSource,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluations.repository import EvaluationRepository
from app.integrations.msghub.models import UmsMsg
from app.lib.timezones import KST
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
_Send = EvaluationItemSendStatus
_Status = EvaluationSendStatus
_State = EvaluationState
_Event = EvaluationEventType
_Source = EvaluationSendDateSource
_TODAY = date(2026, 12, 30)
# 경계의 기준 주기 6개월로 계산한 발송일 (검진일 2026-12-01)
_SIX_MONTHS = date(2027, 5, 18)
_THREE_MONTHS = date(2027, 2, 15)


@pytest.fixture(autouse=True)
def _today(mocker: MockerFixture) -> None:
    """오늘은 2026-12-30(KST)이다."""
    clock = mocker.patch("app.evaluation_details.service.datetime")
    clock.now.return_value = datetime(2026, 12, 30, 9, 0, tzinfo=KST)


@pytest.fixture
async def admin() -> Account:
    return await create_account(account_role=AccountRole.ADMIN)


@pytest.fixture
async def headers(client: AsyncClient, admin: Account) -> dict[str, str]:
    return await _login(client, admin)


async def _login(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _dispatch(
    state: EvaluationState = _State.AI_CONFIRM, *, checkup_result: CheckupResult | None = None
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
    small_checkup: SmallCheckup | None = None,
    level: EvaluationLevel = _MEDIUM,
    **state: Any,
) -> CheckupResultEvaluation:
    """검토를 마친 검사. 추적 설정은 그 등급의 기준이다."""
    small_checkup = small_checkup or await _checkup()
    await CheckupResultEvaluationState.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        **({"review_status": EvaluationReviewStatus.CONFIRMED} | state),
    )
    cycle = await EvaluationCycle.get(small_checkup_id=small_checkup.id, level=level)
    await CheckupResultEvaluationFollowup.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        cycle_months=cycle.cycle_months,
        lead_days=cycle.lead_days,
        cycle_source=EvaluationCycleSource.DEFAULT,
    )
    return await CheckupResultEvaluation.create(
        dispatch=dispatch, small_checkup=small_checkup, level=level, ai_level=level
    )


async def _reserve(
    dispatch: CheckupResultDispatch,
    evaluation: CheckupResultEvaluation,
    send_date: date = _SIX_MONTHS,
    status: EvaluationSendStatus = _Status.RESERVED,
) -> CheckupResultEvaluationSendSchedule:
    return await create_checkup_result_evaluation_send_schedule(
        dispatch=dispatch,
        small_checkup=await evaluation.small_checkup,
        send_date=send_date,
        status=status,
    )


async def _read_items(
    client: AsyncClient, headers: dict[str, str], dispatch: CheckupResultDispatch
) -> dict[int, Any]:
    """화면이 읽은 상세. 판정 번호 → 검사."""
    await register_access_reason(client, headers, dispatch.checkup_result_id)
    response = await client.get(
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluations", headers=headers
    )
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()["data"]["items"]}


def _body(
    item: dict[str, Any], send_date: date, cycle_months: int | None = None, **values: Any
) -> dict[str, Any]:
    """화면이 상세에서 읽은 값을 그대로 담은 요청."""
    return {
        "evaluationId": item["id"],
        "currentSendStatus": item["sendStatus"],
        "currentLevel": item["level"],
        "currentActiveScheduleId": item["activeScheduleId"],
        "currentFollowupUpdatedAt": item["followup"]["updatedAt"],
        "sendDate": send_date.isoformat(),
        "cycleMonths": cycle_months,
    } | values


async def _post(
    client: AsyncClient,
    headers: dict[str, str],
    dispatch: CheckupResultDispatch,
    *items: dict[str, Any],
) -> Response:
    return await client.post(
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluations/send-schedules",
        headers=headers,
        json={"items": list(items)},
    )


def _reason(response: Response) -> str:
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "EVALUATION_SCHEDULE_REJECTED"
    reason: str = error["details"][0]["reason"]
    return reason


async def _schedules(
    dispatch: CheckupResultDispatch,
) -> list[CheckupResultEvaluationSendSchedule]:
    return await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch.id).order_by("id")


async def _logs(dispatch: CheckupResultDispatch) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch.id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def _events(dispatch: CheckupResultDispatch) -> list[tuple[Any, ...]]:
    """이벤트. 모두 같은 요청 번호로 남았는지도 본다."""
    events = await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id).order_by("id")
    assert len({event.request_id for event in events}) <= 1
    return [(event.event_type, event.small_checkup_id, event.detail) for event in events]


async def _snapshot(dispatch: CheckupResultDispatch) -> list[list[dict[str, Any]]]:
    """이 결과에 딸린 줄 전부. 거절한 요청이 아무것도 바꾸지 않았는지 볼 때 쓴다."""
    return [
        await CheckupResultDispatch.filter(id=dispatch.id).values(),
        *[
            await model.filter(dispatch_id=dispatch.id).order_by("id").values()
            for model in (
                CheckupResultEvaluationState,
                CheckupResultEvaluationEvent,
                CheckupResultEvaluationFollowup,
                CheckupResultEvaluationSendSchedule,
                CheckupResultDispatchStateLog,
            )
        ],
    ]


async def test_schedule_saves_schedules_and_followups(
    client: AsyncClient, headers: dict[str, str], admin: Account
) -> None:
    dispatch = await _dispatch()
    by_default, by_cycle, by_date = [await _item(dispatch) for _ in range(3)]
    left = await _item(dispatch)
    seen = await _read_items(client, headers, dispatch)

    response = await _post(
        client,
        headers,
        dispatch,
        _body(seen[by_default.id], _SIX_MONTHS, 6),
        _body(seen[by_cycle.id], _THREE_MONTHS, 3),
        _body(seen[by_date.id], _TODAY),
    )

    assert response.status_code == 200, response.text
    assert [
        (
            row.small_checkup_id,
            row.send_date,
            row.status,
            row.account_id,
            row.level,
            row.cycle_months,
            row.lead_days,
            row.send_date_source,
            row.planned_send_round,
        )
        for row in await _schedules(dispatch)
    ] == [
        (evaluation.small_checkup_id, send_date, "RESERVED", admin.id, "MEDIUM", *followup, 1)
        for evaluation, send_date, followup in (
            (by_default, _SIX_MONTHS, (6, 14, _Source.DEFAULT_CYCLE)),
            (by_cycle, _THREE_MONTHS, (3, 14, _Source.SELECTED_CYCLE)),
            # 날을 직접 지정하면 앞 주기를 그대로 둔다
            (by_date, _TODAY, (6, 14, _Source.CUSTOM)),
        )
    ]
    followups = await CheckupResultEvaluationFollowup.filter(dispatch_id=dispatch.id).order_by("id")
    assert [
        (row.cycle_months, row.cycle_source, row.custom_send_date, row.updated_by_id)
        for row in followups
    ] == [
        # 바뀐 값이 없으면 수정한 사람도 그대로다
        (6, "DEFAULT", None, None),
        (3, "SELECTED", None, admin.id),
        (6, "DEFAULT", _TODAY, admin.id),
        (6, "DEFAULT", None, None),
    ]
    unchanged = {"cycle_months": 6, "lead_days": 14, "cycle_source": "DEFAULT"}
    before = unchanged | {"custom_send_date": None}
    assert await _events(dispatch) == [
        (
            _Event.FOLLOWUP_CHANGED,
            by_cycle.small_checkup_id,
            {"from": before, "to": before | {"cycle_months": 3, "cycle_source": "SELECTED"}},
        ),
        (
            _Event.FOLLOWUP_CHANGED,
            by_date.small_checkup_id,
            {"from": before, "to": before | {"custom_send_date": "2026-12-30"}},
        ),
        *[
            (_Event.SCHEDULED, evaluation.small_checkup_id, {"send_date": send_date, "round": 1})
            for evaluation, send_date in (
                (by_default, "2027-05-18"),
                (by_cycle, "2027-02-15"),
                (by_date, "2026-12-30"),
            )
        ],
    ]
    assert await _logs(dispatch) == [("SENDING", admin.id)]
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    assert (saved.evaluation_state, saved.account_id) == (_State.SENDING, None)
    assert saved.evaluation_edited_at is not None
    # 응답은 상세의 검사와 같고, 보내지 않은 검사는 없다
    detail = await _read_items(client, headers, dispatch)
    assert response.json()["data"]["items"] == [
        item for item in detail.values() if item["id"] != left.id
    ]
    assert detail[left.id]["sendStatus"] == "NONE"
    # 알림톡은 발송일에 발송 작업이 넣는다
    assert await UmsMsg.all().count() == 0


async def test_reschedule_cancels_old_and_creates_new(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch(_State.SENDING)
    state: dict[str, Any] = {"send_status": _Send.SCHEDULED, "send_date": _SIX_MONTHS}
    evaluation, other = await _item(dispatch, **state), await _item(dispatch, **state)
    await _reserve(dispatch, evaluation)
    await _reserve(dispatch, other)
    # 앞에서 날을 직접 지정해 두었다
    await CheckupResultEvaluationFollowup.filter(
        small_checkup_id=evaluation.small_checkup_id
    ).update(custom_send_date=_TODAY)
    seen = await _read_items(client, headers, dispatch)

    response = await _post(client, headers, dispatch, _body(seen[evaluation.id], _THREE_MONTHS, 3))

    assert response.status_code == 200, response.text
    assert [
        (row.small_checkup_id, row.send_date, row.status) for row in await _schedules(dispatch)
    ] == [
        (evaluation.small_checkup_id, _SIX_MONTHS, _Status.CANCEL),
        (other.small_checkup_id, _SIX_MONTHS, _Status.RESERVED),
        (evaluation.small_checkup_id, _THREE_MONTHS, _Status.RESERVED),
    ]
    followup = await CheckupResultEvaluationFollowup.get(
        small_checkup_id=evaluation.small_checkup_id
    )
    assert (followup.cycle_months, followup.custom_send_date) == (3, None)
    # 날짜를 바꾼 것은 취소가 아니라 일정 변경 하나다
    assert (await _events(dispatch))[1:] == [
        (
            _Event.RESCHEDULED,
            evaluation.small_checkup_id,
            {"from_date": "2027-05-18", "to_date": "2027-02-15"},
        )
    ]
    assert await _logs(dispatch) == []


async def test_schedule_reviewed_item_while_others_need_review(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch(_State.AI_SUCCESS)
    evaluation = await _item(dispatch)
    await _item(dispatch, review_status=EvaluationReviewStatus.PENDING)
    seen = await _read_items(client, headers, dispatch)

    response = await _post(client, headers, dispatch, _body(seen[evaluation.id], _SIX_MONTHS, 6))

    assert response.status_code == 200, response.text
    assert response.json()["data"]["items"][0]["sendStatus"] == "SCHEDULED"
    # 검토할 검사가 남아 있어 수검자의 상태는 그대로다
    assert (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_state == _State.AI_SUCCESS
    assert await _logs(dispatch) == []


async def test_schedule_again_after_level_changed_counts_round(
    client: AsyncClient, headers: dict[str, str], admin: Account
) -> None:
    dispatch = await _dispatch(_State.ALL_SENT)
    evaluation = await _item(
        dispatch, level=_HIGH, send_status=_Send.SENT, send_round=1, sent_level=_MEDIUM
    )
    await _reserve(dispatch, evaluation, status=_Status.SUCCESS)
    await _reserve(dispatch, evaluation, status=_Status.FAIL)
    await _reserve(dispatch, evaluation, status=_Status.SUCCESS)
    await CheckupResultEvaluationState.filter(dispatch_id=dispatch.id).update(send_round=2)
    seen = await _read_items(client, headers, dispatch)

    response = await _post(
        client, headers, dispatch, _body(seen[evaluation.id], date(2026, 12, 31), 0)
    )

    assert response.status_code == 200, response.text
    rows = await _schedules(dispatch)
    # 끝난 줄은 그대로 두고 새 예약을 쌓는다
    assert [row.status for row in rows] == ["SUCCESS", "FAIL", "SUCCESS", "RESERVED"]
    assert (rows[-1].planned_send_round, rows[-1].level) == (3, _HIGH)
    assert await _logs(dispatch) == [("SENDING", admin.id)]


async def test_schedule_ignores_schedules_before_reclassification(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    # 앞 분류의 예약은 화면에 보이지 않고 유소견 상태도 정하지 않는다
    dispatch = await _dispatch()
    evaluation, other = await _item(dispatch), await _item(dispatch)
    for item, status in ((evaluation, _Status.RESERVED), (other, _Status.SUCCESS)):
        schedule = await _reserve(dispatch, item, status=status)
        await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
            created_at=datetime.now(UTC) - timedelta(days=1)
        )
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch, event_type=_Event.CLASSIFIED, request_id="classify"
    )
    seen = await _read_items(client, headers, dispatch)
    assert seen[evaluation.id]["activeScheduleId"] is None

    response = await _post(client, headers, dispatch, _body(seen[evaluation.id], _SIX_MONTHS, 6))

    assert response.status_code == 200, response.text
    assert [row.status for row in await _schedules(dispatch)] == ["CANCEL", "SUCCESS", "RESERVED"]


@pytest.mark.parametrize(
    ("state", "body", "reason"),
    [
        ({"review_status": EvaluationReviewStatus.PENDING}, {}, "NOT_REVIEWED"),
        ({}, {"currentSendStatus": "SCHEDULED"}, "SEND_STATUS_CHANGED"),
        ({"send_status": _Send.SENT, "sent_level": _MEDIUM}, {}, "ALREADY_SENT"),
        ({}, {"currentLevel": "HIGH"}, "LEVEL_CHANGED"),
        ({}, {"currentActiveScheduleId": 999999}, "SCHEDULE_CHANGED"),
        (
            {},
            {"currentFollowupUpdatedAt": "2026-12-29T09:00:00+09:00"},
            "FOLLOWUP_CHANGED",
        ),
        ({}, {"cycleMonths": 0, "sendDate": "2026-12-31"}, "CYCLE_NOT_ALLOWED"),
        ({}, {"cycleMonths": 1, "sendDate": "2026-12-31"}, "CYCLE_NOT_ALLOWED"),
        ({}, {"cycleMonths": 3, "sendDate": "2027-02-16"}, "SEND_DATE_MISMATCH"),
    ],
)
async def test_schedule_rejects_and_changes_nothing(
    client: AsyncClient,
    headers: dict[str, str],
    state: dict[str, Any],
    body: dict[str, Any],
    reason: str,
) -> None:
    dispatch = await _dispatch()
    good = await _item(dispatch, await _checkup("혈당"))
    bad = await _item(dispatch, await _checkup("LDL"), **state)
    seen = await _read_items(client, headers, dispatch)
    followup = await CheckupResultEvaluationFollowup.get(small_checkup_id=bad.small_checkup_id)
    updated_at = followup.updated_at.isoformat(timespec="seconds")
    seen_bad = _body(seen[bad.id] | {"followup": {"updatedAt": updated_at}}, _SIX_MONTHS, 6)
    before = await _snapshot(dispatch)

    response = await _post(
        client, headers, dispatch, _body(seen[good.id], _THREE_MONTHS, 3), seen_bad | body
    )

    assert _reason(response) == reason
    error = response.json()["error"]
    assert error["details"] == [{"evaluationId": bad.id, "reason": reason}]
    assert error["message"].startswith("LDL: ")
    assert await _snapshot(dispatch) == before


async def test_schedule_without_state_followup_or_cycle_is_rejected(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluations = [await _item(dispatch) for _ in range(3)]
    without_state, without_followup, without_cycle = evaluations
    seen = await _read_items(client, headers, dispatch)
    await CheckupResultEvaluationState.filter(
        small_checkup_id=without_state.small_checkup_id
    ).delete()
    await CheckupResultEvaluationFollowup.filter(
        small_checkup_id=without_followup.small_checkup_id
    ).delete()
    await EvaluationCycle.filter(
        small_checkup_id=without_cycle.small_checkup_id, level=_MEDIUM
    ).delete()

    reasons = [
        _reason(await _post(client, headers, dispatch, _body(seen[row.id], _SIX_MONTHS)))
        for row in evaluations
    ]

    assert reasons == ["STATE_NOT_READY", "FOLLOWUP_CHANGED", "STANDARD_MISSING"]


async def test_claimed_schedule_is_not_changed(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch(_State.SENDING)
    evaluation = await _item(dispatch, send_status=_Send.SCHEDULED, send_date=_SIX_MONTHS)
    schedule = await _reserve(dispatch, evaluation)
    await CheckupResultEvaluationSendSchedule.filter(id=schedule.id).update(
        claimed_at=datetime.now(UTC)
    )
    seen = await _read_items(client, headers, dispatch)
    before = await _snapshot(dispatch)

    response = await _post(client, headers, dispatch, _body(seen[evaluation.id], _THREE_MONTHS, 3))

    assert _reason(response) == "SEND_RESULT_PENDING"
    assert await _snapshot(dispatch) == before


async def test_schedule_claimed_while_scheduling_rolls_back(
    client: AsyncClient, headers: dict[str, str], mocker: MockerFixture
) -> None:
    dispatch = await _dispatch(_State.SENDING)
    state: dict[str, Any] = {"send_status": _Send.SCHEDULED, "send_date": _SIX_MONTHS}
    evaluations = [await _item(dispatch, **state) for _ in range(2)]
    for evaluation in evaluations:
        await _reserve(dispatch, evaluation)
    seen = await _read_items(client, headers, dispatch)
    before = await _snapshot(dispatch)
    claimed_id = (await _schedules(dispatch))[1].id
    cancel = EvaluationRepository.cancel_send_schedule

    async def cancel_unless_claimed(self: EvaluationRepository, schedule_id: int) -> bool:
        return schedule_id != claimed_id and await cancel(self, schedule_id)

    mocker.patch.object(EvaluationRepository, "cancel_send_schedule", cancel_unless_claimed)

    response = await _post(
        client,
        headers,
        dispatch,
        *[_body(seen[evaluation.id], _THREE_MONTHS, 3) for evaluation in evaluations],
    )

    assert _reason(response) == "SEND_RESULT_PENDING"
    assert response.json()["error"]["details"][0]["evaluationId"] == evaluations[1].id
    assert await _snapshot(dispatch) == before


async def test_schedule_past_date_returns_400(client: AsyncClient, headers: dict[str, str]) -> None:
    dispatch = await _dispatch()
    good, bad = await _item(dispatch), await _item(dispatch)
    seen = await _read_items(client, headers, dispatch)

    response = await _post(
        client,
        headers,
        dispatch,
        _body(seen[good.id], _TODAY),
        _body(seen[bad.id], _TODAY - timedelta(days=1)),
    )

    assert response.status_code == 400
    error = response.json()["error"]
    # 운영이 아닌 환경(테스트)은 오늘부터다
    assert (error["code"], error["details"]) == (
        "EVALUATION_SEND_DATE_INVALID",
        [{"evaluationId": bad.id, "earliestSendDate": "2026-12-30"}],
    )
    assert await _schedules(dispatch) == []


@pytest.mark.parametrize("state", [_State.REGISTERED, _State.AI_PROCESSING, _State.AI_FAILURE])
async def test_schedule_before_classification_returns_409(
    client: AsyncClient, headers: dict[str, str], state: EvaluationState
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    seen = await _read_items(client, headers, dispatch)
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_state=state)

    response = await _post(client, headers, dispatch, _body(seen[evaluation.id], _SIX_MONTHS, 6))

    assert response.status_code == 409
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_NOT_SCHEDULABLE",
        [{"evaluationState": state.value}],
    )


async def test_schedule_unknown_evaluations_returns_404(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    known, unjudged = await _item(dispatch), await _item(dispatch)
    unmanaged = await _item(dispatch, await _checkup(is_evaluation_use=False))
    of_other = await _item(await _dispatch())
    seen = (await _read_items(client, headers, dispatch))[known.id]
    await CheckupResultEvaluation.filter(id=unjudged.id).update(level=None)
    unknown = [unjudged, unmanaged, of_other]

    response = await _post(
        client,
        headers,
        dispatch,
        *[_body(seen | {"id": row.id}, _SIX_MONTHS, 6) for row in (known, *unknown)],
    )

    assert response.status_code == 404
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_NOT_FOUND",
        [{"evaluationId": row.id} for row in unknown],
    )
    assert await _schedules(dispatch) == []


async def test_schedule_checks_center_scope(client: AsyncClient, headers: dict[str, str]) -> None:
    own = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=own.id)
    user_headers = await _login(client, user)
    dispatch = await _dispatch(checkup_result=await create_checkup_result(center=own))
    evaluation = await _item(dispatch)
    other = await _dispatch()
    other_evaluation = await _item(other)
    seen = await _read_items(client, headers, dispatch)
    other_seen = await _read_items(client, headers, other)

    allowed = await _post(
        client, user_headers, dispatch, _body(seen[evaluation.id], _SIX_MONTHS, 6)
    )
    denied = await _post(
        client, user_headers, other, _body(other_seen[other_evaluation.id], _SIX_MONTHS, 6)
    )

    assert allowed.status_code == 200, allowed.text
    assert [row.account_id for row in await _schedules(dispatch)] == [user.id]
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "CENTER_ACCESS_DENIED")
    assert await _schedules(other) == []


_VALID = {
    "evaluationId": 1,
    "currentSendStatus": "NONE",
    "currentLevel": "LOW",
    "currentActiveScheduleId": None,
    "currentFollowupUpdatedAt": "2026-12-29T09:00:00+09:00",
    "sendDate": "2027-01-10",
    "cycleMonths": None,
}


async def test_schedule_unknown_result_returns_404(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/checkup-results/999999/evaluations/send-schedules",
        headers=headers,
        json={"items": [_VALID]},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"


@pytest.mark.parametrize(
    "items",
    [
        [],
        [_VALID, _VALID],
        [_VALID | {"cycleMonths": 5}],
        [_VALID | {"sendDate": "2027-13-01"}],
        # 화면이 본 값과 고른 주기는 null 이어도 꼭 보낸다
        *[[{key: value for key, value in _VALID.items() if key != missing}] for missing in _VALID],
    ],
)
async def test_schedule_invalid_body_returns_400(
    client: AsyncClient, headers: dict[str, str], items: list[dict[str, Any]]
) -> None:
    response = await client.post(
        "/api/v1/checkup-results/1/evaluations/send-schedules",
        headers=headers,
        json={"items": items},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_schedule_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/checkup-results/1/evaluations/send-schedules", json={"items": [_VALID]}
    )

    assert response.status_code == 401
