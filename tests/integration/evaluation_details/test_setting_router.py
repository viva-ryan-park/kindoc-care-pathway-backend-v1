"""유소견 의료진 소견·안내 수정·알림톡 미리보기 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient, Response
from pytest_mock import MockerFixture

from app.audit_logs.repository import AuditLogRepository
from app.db.models import (
    AccessLog,
    Account,
    AuditLog,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationEvent,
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
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_results import (
    EvaluationClassifyFailReason,
    EvaluationEventType,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationReviewStatus,
    EvaluationState,
)
from tests.access_reasons import register_access_reason
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.logins import post_login

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_PENDING, _CONFIRMED = EvaluationReviewStatus.PENDING, EvaluationReviewStatus.CONFIRMED
_SHARED = [_MEDIUM, _HIGH]
_State = EvaluationState
_Event = EvaluationEventType
_Source = EvaluationRequiredTextSource
_LONG_TEXT = "가" * 21_846  # UTF-8 65,538바이트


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


async def _dispatch(
    state: EvaluationState = _State.AI_CONFIRM, *, checkup_result: CheckupResult | None = None
) -> CheckupResultDispatch:
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    dispatch.evaluation_state = state
    await dispatch.save()
    return dispatch


async def _item(
    dispatch: CheckupResultDispatch,
    level: EvaluationLevel | None = _MEDIUM,
    *,
    review_status: EvaluationReviewStatus | None = _CONFIRMED,
    small_checkup: SmallCheckup | None = None,
    **state: Any,
) -> CheckupResultEvaluation:
    """판정과 검사별 상태 한 줄씩. review_status 가 None 이면 상태를 만들지 않는다."""
    if small_checkup is None:
        small_checkup = await create_small_checkup(name="LDL", is_evaluation_use=True)
        for row_level in EvaluationLevel:
            await EvaluationCycle.create(
                small_checkup=small_checkup, level=row_level, cycle_months=6, lead_days=14
            )
    if review_status is not None:
        await CheckupResultEvaluationState.create(
            dispatch=dispatch, small_checkup=small_checkup, review_status=review_status, **state
        )
    return await CheckupResultEvaluation.create(
        dispatch=dispatch, small_checkup=small_checkup, level=level, ai_level=level
    )


async def _guide(
    evaluation: CheckupResultEvaluation, default_text: EvaluationDefaultText, **values: Any
) -> CheckupResultEvaluationGuide:
    """확정할 때 저장된 안내. 시스템 기본 문구 그대로다."""
    fields: dict[str, Any] = {
        "required_text": default_text.text,
        "required_text_source": _Source.DEFAULT,
    } | values
    return await CheckupResultEvaluationGuide.create(
        dispatch_id=evaluation.dispatch_id,
        small_checkup_id=evaluation.small_checkup_id,
        applied_default_text=default_text,
        **fields,
    )


async def _center_text(
    dispatch: CheckupResultDispatch,
    evaluation: CheckupResultEvaluation,
    text: str | None,
    level: EvaluationLevel = _MEDIUM,
) -> EvaluationCenterDefaultText:
    return await EvaluationCenterDefaultText.create(
        center_id=(await dispatch.checkup_result).center_id,
        small_checkup_id=evaluation.small_checkup_id,
        level=level,
        text=text,
        request_id="request",
    )


def _url(dispatch: CheckupResultDispatch, evaluation_id: int, name: str) -> str:
    return (
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluations/{evaluation_id}/{name}"
    )


async def _put_note(
    client: AsyncClient,
    headers: dict[str, str],
    dispatch: CheckupResultDispatch,
    evaluation_id: int,
    doctor_note: str | None,
) -> Response:
    return await client.put(
        _url(dispatch, evaluation_id, "doctor-note"),
        headers=headers,
        json={"doctorNote": doctor_note},
    )


async def _put_guide(
    client: AsyncClient,
    headers: dict[str, str],
    dispatch: CheckupResultDispatch,
    evaluation: CheckupResultEvaluation,
    **values: Any,
) -> Response:
    """지금 안내를 보고 고친 요청. 값을 넘기면 그 값으로 바꾼다."""
    guide = await CheckupResultEvaluationGuide.get_or_none(
        dispatch_id=dispatch.id, small_checkup_id=evaluation.small_checkup_id
    )
    body = {
        "currentLevel": evaluation.level,
        "currentGuideUpdatedAt": (
            None if guide is None else guide.updated_at.isoformat(timespec="seconds")
        ),
        "requiredText": "고친 문구",
        "additionalText": None,
    } | values
    return await client.put(_url(dispatch, evaluation.id, "guide"), headers=headers, json=body)


def _error(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def _events(
    dispatch: CheckupResultDispatch,
) -> list[tuple[EvaluationEventType, int | None, dict[str, Any]]]:
    events = await CheckupResultEvaluationEvent.filter(dispatch_id=dispatch.id).order_by("id")
    assert len({event.request_id for event in events}) <= 1
    return [(event.event_type, event.account_id, event.detail) for event in events]


# --- 의료진 소견


async def test_save_doctor_note_creates_updates_and_deletes(
    client: AsyncClient, admin: Account, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    other = await _item(dispatch)
    await CheckupResultEvaluationDoctorNote.create(
        dispatch=dispatch, small_checkup_id=other.small_checkup_id, doctor_note="다른 검사"
    )

    async def _notes() -> list[tuple[int, str, int | None]]:
        rows = await CheckupResultEvaluationDoctorNote.all().order_by("id")
        return [(row.small_checkup_id, row.doctor_note, row.updated_by_id) for row in rows]

    kept = (other.small_checkup_id, "다른 검사", None)
    created = await _put_note(client, headers, dispatch, evaluation.id, "  추적 필요\n")
    assert created.status_code == 200, created.text
    assert created.json()["data"] == {"evaluationId": evaluation.id, "doctorNote": "추적 필요"}
    assert await _notes() == [kept, (evaluation.small_checkup_id, "추적 필요", admin.id)]

    await _put_note(client, headers, dispatch, evaluation.id, "재검 권유")
    assert await _notes() == [kept, (evaluation.small_checkup_id, "재검 권유", admin.id)]

    deleted = await _put_note(client, headers, dispatch, evaluation.id, "  ")
    assert deleted.json()["data"]["doctorNote"] is None
    assert await _notes() == [kept]


async def test_save_doctor_note_records_audit_without_text(
    client: AsyncClient, admin: Account, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    code = (await evaluation.small_checkup).code

    for note in ("추적 필요", "추적 필요", "재검 권유", None, None):
        await _put_note(client, headers, dispatch, evaluation.id, note)

    logs = await AuditLog.filter(action=AuditAction.EVALUATION_DOCTOR_NOTE_UPDATED).order_by("id")
    # 바뀌지 않은 저장은 남기지 않는다
    assert [(log.before_value, log.after_value) for log in logs] == [
        (
            {"small_checkup_code": code, "has_doctor_note": before},
            {"small_checkup_code": code, "has_doctor_note": after},
        )
        for before, after in ((False, True), (True, True), (True, False))
    ]
    assert {(log.actor_account_id, log.target_type, log.target_id) for log in logs} == {
        (admin.id, AuditTargetType.CHECKUP_RESULT, str(dispatch.checkup_result_id))
    }
    assert await _events(dispatch) == []


async def test_save_doctor_note_is_rolled_back_when_audit_fails(
    client: AsyncClient, headers: dict[str, str], mocker: MockerFixture
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    mocker.patch.object(AuditLogRepository, "create_audit_log", side_effect=RuntimeError)

    response = await _put_note(client, headers, dispatch, evaluation.id, "추적 필요")

    assert response.status_code == 500
    assert await CheckupResultEvaluationDoctorNote.all().count() == 0


@pytest.mark.parametrize(
    ("state", "level"),
    [
        (_State.AI_SUCCESS, _MEDIUM),
        (_State.AI_SUCCESS, None),
        (_State.ALL_SENT, _HIGH),
        (_State.AI_PROCESSING, _LOW),
    ],
)
async def test_save_doctor_note_does_not_need_review(
    client: AsyncClient,
    headers: dict[str, str],
    state: EvaluationState,
    level: EvaluationLevel | None,
) -> None:
    dispatch = await _dispatch(state)
    evaluation = await _item(dispatch, level, review_status=_PENDING)

    response = await _put_note(client, headers, dispatch, evaluation.id, "추적 필요")

    assert response.status_code == 200, response.text


async def test_save_doctor_note_unresolved_while_classifying_returns_404(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch(_State.AI_PROCESSING)
    evaluation = await _item(dispatch, None, review_status=_PENDING)

    response = await _put_note(client, headers, dispatch, evaluation.id, "추적 필요")

    assert _error(response) == (404, "EVALUATION_NOT_FOUND")


async def test_save_doctor_note_without_state_returns_409(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch, review_status=None)

    response = await _put_note(client, headers, dispatch, evaluation.id, "추적 필요")

    assert _error(response) == (409, "EVALUATION_STATE_NOT_READY")
    assert response.json()["error"]["details"] == [{"evaluationId": evaluation.id}]


@pytest.mark.parametrize("body", [{}, {"doctorNote": _LONG_TEXT}, {"doctor_note": "소견"}])
async def test_save_doctor_note_invalid_body_returns_400(
    client: AsyncClient, headers: dict[str, str], body: dict[str, Any]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)

    response = await client.put(
        _url(dispatch, evaluation.id, "doctor-note"), headers=headers, json=body
    )

    assert _error(response) == (400, "VALIDATION_ERROR")


# --- 안내 수정


async def test_update_guide_saves_custom_text_and_events(
    client: AsyncClient,
    admin: Account,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    guide = await _guide(evaluation, texts[_MEDIUM])
    old = datetime(2026, 12, 1, tzinfo=UTC)
    await CheckupResultEvaluationGuide.filter(id=guide.id).update(updated_at=old)

    response = await _put_guide(
        client,
        headers,
        dispatch,
        evaluation,
        requiredText=" 8시간 금식\r\n물은 가능 ",
        additionalText=" 보호자 동반 ",
    )

    assert response.status_code == 200, response.text
    item = response.json()["data"]["item"]
    assert item["id"] == evaluation.id
    assert (item["guide"] | {"updatedAt": None}) == {
        "requiredText": "8시간 금식\n물은 가능",
        "requiredTextSource": "CUSTOM",
        "defaultText": "MEDIUM 문구",
        "defaultTextId": texts[_MEDIUM].id,
        "centerDefaultText": None,
        "centerDefaultTextId": None,
        "additionalText": "보호자 동반",
        "updatedAt": None,
        "updatedBy": {"id": admin.id, "name": admin.name},
    }
    saved = await CheckupResultEvaluationGuide.get()
    assert saved.updated_at > old + timedelta(days=1)
    assert item["guide"]["updatedAt"] is not None
    assert await EvaluationCenterDefaultText.all().count() == 0
    source = {"default_text_id": texts[_MEDIUM].id, "center_default_text_id": None}
    assert await _events(dispatch) == [
        (
            _Event.REQUIRED_TEXT_CHANGED,
            admin.id,
            {
                "from": source
                | {"required_text_source": "DEFAULT", "required_text": "MEDIUM 문구"},
                "to": source
                | {
                    "required_text_source": "CUSTOM",
                    "required_text": "8시간 금식\n물은 가능",
                },
            },
        ),
        (_Event.ADDITIONAL_TEXT_CHANGED, admin.id, {"from": None, "to": "보호자 동반"}),
    ]


async def test_update_guide_same_content_changes_nothing(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    guide = await _guide(
        evaluation,
        texts[_MEDIUM],
        required_text="첫 줄\r\n둘째 줄 ",
        required_text_source=_Source.CUSTOM,
        additional_text="금식 ",
    )

    response = await _put_guide(
        client,
        headers,
        dispatch,
        evaluation,
        requiredText="첫 줄\n둘째 줄",
        additionalText="금식",
    )

    assert response.status_code == 200, response.text
    saved = await CheckupResultEvaluationGuide.get()
    assert (saved.required_text, saved.additional_text, saved.updated_at, saved.updated_by_id) == (
        "첫 줄\r\n둘째 줄 ",
        "금식 ",
        guide.updated_at,
        None,
    )
    assert await _events(dispatch) == []


async def test_update_guide_can_clear_additional_text_only(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    # 확정한 뒤 시스템 기본 문구가 바뀌어도 필수 안내를 고치지 않으면 출처는 그대로다
    await _guide(evaluation, texts[_MEDIUM], required_text="앞 버전 문구", additional_text="금식")

    await _put_guide(
        client, headers, dispatch, evaluation, requiredText="앞 버전 문구", additionalText=" "
    )

    saved = await CheckupResultEvaluationGuide.get()
    assert (saved.additional_text, saved.required_text_source) == (None, _Source.DEFAULT)
    assert [event[0] for event in await _events(dispatch)] == [_Event.ADDITIONAL_TEXT_CHANGED]


async def test_update_guide_text_same_as_default_restores_source(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    """병원 기본 문구와 같으면 그 출처로, 시스템 기본 문구와 같으면 시스템 출처로 돌아간다."""
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    await _guide(
        evaluation, texts[_LOW], required_text="앞 문구", required_text_source=_Source.CUSTOM
    )
    center = await _center_text(dispatch, evaluation, "병원 문구 ")

    async def _saved(text: str) -> tuple[EvaluationRequiredTextSource, int, int | None]:
        response = await _put_guide(client, headers, dispatch, evaluation, requiredText=text)
        assert response.status_code == 200, response.text
        saved = await CheckupResultEvaluationGuide.get()
        return (
            saved.required_text_source,
            saved.applied_default_text_id,
            saved.applied_center_default_text_id,
        )

    medium_id = texts[_MEDIUM].id
    assert await _saved("병원 문구") == (_Source.CENTER_DEFAULT, medium_id, center.id)
    # 직접 고치면 앞 원본을 남긴다
    assert await _saved("직접 고침") == (_Source.CUSTOM, medium_id, center.id)
    assert await _saved("MEDIUM 문구") == (_Source.DEFAULT, medium_id, None)


@pytest.mark.parametrize(
    ("level", "saved_levels"),
    [(_LOW, [_LOW]), (_MEDIUM, _SHARED), (_HIGH, _SHARED)],
)
async def test_update_guide_saves_center_default_for_shared_levels(
    client: AsyncClient,
    admin: Account,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
    level: EvaluationLevel,
    saved_levels: list[EvaluationLevel],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch, level)
    await _guide(evaluation, texts[level])

    response = await _put_guide(
        client,
        headers,
        dispatch,
        evaluation,
        isCenterDefault=True,
        currentCenterDefaultTextId=None,
    )

    assert response.status_code == 200, response.text
    rows = await EvaluationCenterDefaultText.all().order_by("id")
    center_id = (await dispatch.checkup_result).center_id
    assert [
        (row.center_id, row.small_checkup_id, row.level, row.text, row.created_by_id)
        for row in rows
    ] == [
        (center_id, evaluation.small_checkup_id, saved_level, "고친 문구", admin.id)
        for saved_level in saved_levels
    ]
    applied = next(row for row in rows if row.level == level)
    guide = response.json()["data"]["item"]["guide"]
    assert (guide["requiredTextSource"], guide["centerDefaultTextId"]) == (
        "CENTER_DEFAULT",
        applied.id,
    )
    saved = await CheckupResultEvaluationGuide.get()
    assert saved.applied_center_default_text_id == applied.id
    events = await _events(dispatch)
    assert [event[0] for event in events] == [
        _Event.CENTER_DEFAULT_TEXT_SAVED,
        _Event.REQUIRED_TEXT_CHANGED,
    ]
    assert events[0][2] == {"center_default_text_ids": [row.id for row in rows]}
    event = await CheckupResultEvaluationEvent.all().first()
    assert event is not None
    assert {row.request_id for row in rows} == {event.request_id}


async def test_update_guide_same_center_default_is_not_saved_again(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    await _guide(evaluation, texts[_MEDIUM])
    center = await _center_text(dispatch, evaluation, "병원 문구")
    values: dict[str, Any] = {
        "requiredText": "병원 문구",
        "isCenterDefault": True,
        "currentCenterDefaultTextId": center.id,
    }

    # 질환의심에는 아직 없어 두 등급에 새로 쌓는다
    await _put_guide(client, headers, dispatch, evaluation, **values)
    assert await EvaluationCenterDefaultText.all().count() == 3
    latest = await EvaluationCenterDefaultText.filter(level=_MEDIUM).order_by("-id").first()
    assert latest is not None

    again = await _put_guide(
        client,
        headers,
        dispatch,
        evaluation,
        **(values | {"currentCenterDefaultTextId": latest.id}),
    )

    assert again.status_code == 200, again.text
    assert await EvaluationCenterDefaultText.all().count() == 3


async def _reject_reason(response: Response, evaluation: CheckupResultEvaluation) -> str:
    assert _error(response) == (409, "EVALUATION_GUIDE_REJECTED")
    [detail] = response.json()["error"]["details"]
    assert detail["evaluationId"] == evaluation.id
    assert await CheckupResultEvaluationEvent.all().count() == 0
    return str(detail["reason"])


async def test_update_guide_rejects_changed_values(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    await _guide(evaluation, texts[_MEDIUM])
    await _center_text(dispatch, evaluation, "병원 문구")

    for values, reason in (
        ({"currentLevel": "HIGH"}, "LEVEL_CHANGED"),
        ({"currentGuideUpdatedAt": None}, "GUIDE_CHANGED"),
        ({"currentGuideUpdatedAt": "2026-12-01T09:00:00+09:00"}, "GUIDE_CHANGED"),
        (
            {"isCenterDefault": True, "currentCenterDefaultTextId": None},
            "CENTER_DEFAULT_CHANGED",
        ),
    ):
        response = await _put_guide(client, headers, dispatch, evaluation, **values)
        assert await _reject_reason(response, evaluation) == reason

    assert await EvaluationCenterDefaultText.all().count() == 1


@pytest.mark.parametrize(
    ("state", "review_status"),
    [
        (_State.AI_SUCCESS, _PENDING),
        # 다시 분류하는 중에는 검토 기록이 남아 있어도 받지 않는다
        (_State.AI_PROCESSING, _CONFIRMED),
        (_State.AI_FAILURE, _CONFIRMED),
    ],
)
async def test_update_guide_rejects_not_reviewed(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
    state: EvaluationState,
    review_status: EvaluationReviewStatus,
) -> None:
    dispatch = await _dispatch(state)
    evaluation = await _item(dispatch, review_status=review_status)
    await _guide(evaluation, texts[_MEDIUM])

    response = await _put_guide(client, headers, dispatch, evaluation)

    assert await _reject_reason(response, evaluation) == "NOT_REVIEWED"


async def test_update_guide_rejects_without_guide_or_default_text(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)

    response = await _put_guide(client, headers, dispatch, evaluation)
    assert await _reject_reason(response, evaluation) == "GUIDE_NOT_READY"

    # 새로 발행한 버전에 이 등급의 문구가 없다
    await _guide(evaluation, texts[_MEDIUM])
    version = await EvaluationDefaultTextVersion.create(version=902, published_at=datetime.now(UTC))
    await EvaluationDefaultText.create(version=version, level=_LOW, text="정상만")

    response = await _put_guide(client, headers, dispatch, evaluation)
    assert await _reject_reason(response, evaluation) == "STANDARD_MISSING"


@pytest.mark.parametrize(
    "values",
    [
        {"requiredText": " \r\n "},
        {"requiredText": _LONG_TEXT},
        {"additionalText": "가" * 201},
        {"isCenterDefault": True},
        {"currentLevel": None},
    ],
)
async def test_update_guide_invalid_body_returns_400(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
    values: dict[str, Any],
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    await _guide(evaluation, texts[_MEDIUM])

    response = await _put_guide(client, headers, dispatch, evaluation, **values)

    assert _error(response) == (400, "VALIDATION_ERROR")


# --- 알림톡 미리보기


@pytest.mark.parametrize(
    ("level", "guide_type", "preparation"),
    [
        (_LOW, "정기검사", "다음 정기 검진 때 함께 확인해요"),
        (_MEDIUM, "추적검사", "병원의 검사 준비 안내가 있어요. 보고서에서 꼭 확인해 주세요"),
        (_HIGH, "추적검사", "병원의 검사 준비 안내가 있어요. 보고서에서 꼭 확인해 주세요"),
    ],
)
async def test_get_alimtalk_preview(
    client: AsyncClient,
    admin: Account,
    headers: dict[str, str],
    level: EvaluationLevel,
    guide_type: str,
    preparation: str,
) -> None:
    center = await create_checkup_center(name_kor="미리내병원", tel="02-123-4567")
    checkup_result = await create_checkup_result(center=center)
    checkup_result.checkup_date = datetime(2026, 11, 30, 16, tzinfo=UTC)
    await checkup_result.save()
    dispatch = await _dispatch(checkup_result=checkup_result)
    evaluation = await _item(dispatch, level)
    await register_access_reason(client, headers, dispatch.checkup_result_id)

    response = await client.get(_url(dispatch, evaluation.id, "alimtalk-preview"), headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "emphasisSubtitle": "건강검진 결과 안내",
        "emphasisTitle": f"{guide_type} 안내",
        "body": (
            "홍길동님, 안녕하세요.\n"
            f"2026-12-01 미리내병원 검진 결과에 따라 {guide_type} 시기를 안내드려요.\n\n"
            "■ 검사항목 : LDL\n"
            f"■ 방문 전 준비 : {preparation}\n"
            "■ 문의 : 02-123-4567\n\n"
            "※ 방문 시 신분증을 지참해 주세요.\n"
            "▶ 아래 3D 유소견 보고서 보기를 통해, 유소견 확인과 추가로 필요한 검사를 확인 할 수 "
            "있어요."
        ),
        "buttons": ["3D 유소견 보고서 보기", "권장 검사 확인하기"],
    }
    log = await AccessLog.get()
    assert (log.account_id, log.action, log.checkup_result_id) == (
        admin.id,
        AccessAction.VIEW,
        dispatch.checkup_result_id,
    )
    assert await CheckupResultEvaluationSendSchedule.all().count() == 0


async def test_get_alimtalk_preview_without_tel_drops_contact_line(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    center = await create_checkup_center(tel=" ")
    dispatch = await _dispatch(checkup_result=await create_checkup_result(center=center))
    evaluation = await _item(dispatch)
    await register_access_reason(client, headers, dispatch.checkup_result_id)

    response = await client.get(_url(dispatch, evaluation.id, "alimtalk-preview"), headers=headers)

    body = response.json()["data"]["body"]
    assert "문의" not in body
    assert "꼭 확인해 주세요\n\n※" in body


@pytest.mark.parametrize(
    ("state", "level", "review_status"),
    [
        (_State.AI_SUCCESS, _MEDIUM, _PENDING),
        (_State.AI_PROCESSING, _MEDIUM, _CONFIRMED),
        # 확인불가
        (_State.AI_CONFIRM, None, _CONFIRMED),
    ],
)
async def test_get_alimtalk_preview_not_reviewed_returns_409(
    client: AsyncClient,
    headers: dict[str, str],
    state: EvaluationState,
    level: EvaluationLevel | None,
    review_status: EvaluationReviewStatus,
) -> None:
    dispatch = await _dispatch(state)
    evaluation = await _item(dispatch, level, review_status=review_status)
    await register_access_reason(client, headers, dispatch.checkup_result_id)

    response = await client.get(_url(dispatch, evaluation.id, "alimtalk-preview"), headers=headers)

    assert _error(response) == (409, "EVALUATION_NOT_REVIEWED")
    assert await AccessLog.all().count() == 0


async def test_get_alimtalk_preview_admin_without_reason_returns_403(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)

    response = await client.get(_url(dispatch, evaluation.id, "alimtalk-preview"), headers=headers)

    assert _error(response) == (403, "ACCESS_REASON_REQUIRED")


async def test_all_unresolved_result_accepts_reviewed_item(
    client: AsyncClient,
    headers: dict[str, str],
    texts: dict[EvaluationLevel, EvaluationDefaultText],
) -> None:
    """AI 가 모든 검사를 판정하지 못한 분류실패는 분류가 끝난 것으로 본다."""
    dispatch = await _dispatch(_State.AI_FAILURE)
    await CheckupResultEvaluationEvent.create(
        dispatch=dispatch,
        event_type=_Event.CLASSIFY_FAILED,
        request_id="request",
        detail={"reason": EvaluationClassifyFailReason.ALL_UNRESOLVED},
    )
    unresolved = await _item(dispatch, None, review_status=_PENDING)
    evaluation = await _item(dispatch)
    await _guide(evaluation, texts[_MEDIUM])

    note = await _put_note(client, headers, dispatch, unresolved.id, "직접 확인")
    assert note.status_code == 200, note.text

    updated = await _put_guide(client, headers, dispatch, evaluation)
    assert updated.status_code == 200, updated.text


# --- 세 API 가 함께 지키는 것


async def _call(client: AsyncClient, headers: dict[str, str], name: str, url: str) -> Response:
    if name == "alimtalk-preview":
        return await client.get(url, headers=headers)
    body: dict[str, Any] = (
        {"doctorNote": "소견"}
        if name == "doctor-note"
        else {
            "currentLevel": "MEDIUM",
            "currentGuideUpdatedAt": None,
            "requiredText": "문구",
            "additionalText": None,
        }
    )
    return await client.put(url, headers=headers, json=body)


_NAMES = pytest.mark.parametrize("name", ["doctor-note", "guide", "alimtalk-preview"])


@_NAMES
async def test_other_center_returns_403(client: AsyncClient, name: str) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    response = await _call(
        client, await _login(client, account), name, _url(dispatch, evaluation.id, name)
    )

    assert _error(response) == (403, "CENTER_ACCESS_DENIED")
    assert await CheckupResultEvaluationDoctorNote.all().count() == 0


@_NAMES
async def test_own_center_account_is_accepted(
    client: AsyncClient, name: str, texts: dict[EvaluationLevel, EvaluationDefaultText]
) -> None:
    dispatch = await _dispatch()
    evaluation = await _item(dispatch)
    await _guide(evaluation, texts[_MEDIUM])
    center_id = (await dispatch.checkup_result).center_id
    account = await create_account(account_role=AccountRole.USER, center_id=center_id)
    headers = await _login(client, account)

    if name == "guide":
        response = await _put_guide(client, headers, dispatch, evaluation)
    else:
        response = await _call(client, headers, name, _url(dispatch, evaluation.id, name))

    assert response.status_code == 200, response.text


@_NAMES
async def test_unknown_evaluation_or_result_returns_404(
    client: AsyncClient, headers: dict[str, str], name: str
) -> None:
    dispatch = await _dispatch()
    other = await _item(await _dispatch())
    unmanaged = await _item(
        dispatch, small_checkup=await create_small_checkup(is_evaluation_use=False)
    )

    for evaluation_id in (other.id, unmanaged.id, 999_999):
        response = await _call(client, headers, name, _url(dispatch, evaluation_id, name))
        assert _error(response) == (404, "EVALUATION_NOT_FOUND")
        assert response.json()["error"]["details"] == [{"evaluationId": evaluation_id}]

    url = f"/api/v1/checkup-results/999999/evaluations/{other.id}/{name}"
    assert _error(await _call(client, headers, name, url)) == (404, "CHECKUP_RESULT_NOT_FOUND")


@_NAMES
async def test_no_token_returns_401(client: AsyncClient, name: str) -> None:
    response = await _call(client, {}, name, f"/api/v1/checkup-results/1/evaluations/1/{name}")

    assert response.status_code == 401
