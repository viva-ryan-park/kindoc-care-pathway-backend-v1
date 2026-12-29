"""유소견 현황 목록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationState,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType
from app.enums.checkup_results import (
    CheckupType,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationState,
    ReservationType,
)
from app.lib.timezones import KST, to_kst
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result_detail
from tests.logins import post_login

_LOW, _MEDIUM, _HIGH = EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH
_PENDING, _CONFIRMED = EvaluationReviewStatus.PENDING, EvaluationReviewStatus.CONFIRMED
_Send = EvaluationItemSendStatus

_URL = "/api/v1/evaluations"
# 기간을 정해 부르는 테스트가 쓰는 하루 (KST 2026-12-01)
_DAY = "2026-12-01"
_DAY_START = datetime(2026, 11, 30, 15, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return await _headers(client, await create_account(account_role=AccountRole.ADMIN))


async def _given_result(
    center: CheckupCenter,
    *,
    name: str = "홍길동",
    birthday: date = date(1980, 1, 2),
    checkup_type: CheckupType = CheckupType.TOTAL,
    checkup_date: datetime = _DAY_START,
    evaluation_state: EvaluationState = EvaluationState.REGISTERED,
    edited_at: datetime | None = _DAY_START,
    resv_type: ReservationType = ReservationType.WALK_IN,
) -> CheckupResult:
    checkup_result = await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name=name,
        target_gender=2,
        target_birthday=birthday,
        center=center,
        checkup_type=checkup_type,
        checkup_date=checkup_date,
    )
    await CheckupResultDispatch.create(
        checkup_result=checkup_result,
        resv_type=resv_type,
        target_phone="01012345678",
        evaluation_state=evaluation_state,
        evaluation_edited_at=edited_at,
    )
    return checkup_result


async def _dispatch_id(checkup_result: CheckupResult) -> int:
    dispatch_id: int = (await CheckupResultDispatch.get(checkup_result_id=checkup_result.id)).id
    return dispatch_id


async def _checkup(
    code: str, *, category: str | None = "간", order: int = 1, **values: Any
) -> SmallCheckup:
    """판정 대상 검사."""
    return await create_small_checkup(
        code=code,
        is_evaluation_use=True,
        evaluation_group=category,
        evaluation_group_display_name=category,
        evaluation_group_sort_order=order,
        **values,
    )


async def _item(
    checkup_result: CheckupResult,
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None = _HIGH,
    review: EvaluationReviewStatus = _CONFIRMED,
    send: EvaluationItemSendStatus = _Send.NONE,
    send_round: int = 0,
) -> None:
    """판정과 검사별 상태 한 줄씩."""
    dispatch_id = await _dispatch_id(checkup_result)
    await CheckupResultEvaluation.create(
        dispatch_id=dispatch_id, small_checkup=small_checkup, level=level
    )
    await CheckupResultEvaluationState.create(
        dispatch_id=dispatch_id,
        small_checkup=small_checkup,
        review_status=review,
        send_status=send,
        send_round=send_round,
    )


async def _event(
    checkup_result: CheckupResult,
    event_type: EvaluationEventType,
    account: Account | None = None,
    **detail: str,
) -> None:
    await CheckupResultEvaluationEvent.create(
        dispatch_id=await _dispatch_id(checkup_result),
        event_type=event_type,
        account=account,
        request_id="request",
        detail=detail,
    )


async def _list(client: AsyncClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    query = {"startDate": _DAY, "endDate": _DAY, **params}
    response = await client.get(_URL, headers=headers, params=query)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


def _ids(data: dict[str, Any]) -> list[int]:
    return [item["id"] for item in data["items"]]


async def test_list_evaluations_returns_item_page_and_counts(client: AsyncClient) -> None:
    center = await create_checkup_center(code="H00007", name_kor="강남센터")
    writer, other = await create_account(), await create_account()
    await Account.filter(id=writer.id).update(name="이검토")
    result = await _given_result(
        center, checkup_type=CheckupType.RECRUIT, evaluation_state=EvaluationState.SENDING
    )
    codes = ("CH10", "CH11", "CH12", "CH13", "CH14", "CH15", "CH16", "CH17", "CH18")
    names = ("나", "가", "라", "다", "마", "바", "사", "아", "자")
    checkups = [
        await _checkup(code, name=name, category="혈액" if code == "CH18" else "간")
        for code, name in zip(codes, names, strict=True)
    ]
    await _item(result, checkups[0], _HIGH, send=_Send.SENT, send_round=2)
    await _item(result, checkups[1], _HIGH, send=_Send.SCHEDULED, send_round=1)
    await _item(result, checkups[2], _LOW, send=_Send.FAILED)
    await _item(result, checkups[3], _MEDIUM, send=_Send.CANCELED)
    await _item(result, checkups[4], _MEDIUM)
    await _item(result, checkups[5], _MEDIUM, review=_PENDING)
    # 분류 보류와 확인불가
    await _item(result, checkups[6], None, review=_PENDING)
    await _item(result, checkups[7], None)
    # 판정 대상이 아닌 검사는 세지 않는다
    await _item(result, await create_small_checkup(code="CH99"), _HIGH, review=_PENDING)
    await _event(result, EvaluationEventType.REVIEWED, other)
    await _event(result, EvaluationEventType.SCHEDULED, writer)
    # 시스템 처리와 등록은 작성자로 보지 않는다
    await _event(result, EvaluationEventType.CANCELED)
    await _event(result, EvaluationEventType.REGISTERED, other)

    data = await _list(client, await _admin_headers(client))

    assert data == {
        "items": [
            {
                "id": result.id,
                "targetName": "홍*동",
                "targetBirthday": "1980-**-**",
                "targetGender": 2,
                "centerCode": "H00007",
                "centerName": "강남센터",
                "checkupDate": "2026-12-01",
                "resvType": "WALK_IN",
                "checkupType": "RECRUIT",
                "editedAt": "2026-12-01T00:00:00+09:00",
                "patientState": "REVIEW_REQUIRED",
                "reviewRequiredCount": 2,
                "unclassifiedCount": 1,
                "sendRound": 2,
                "sendCount": {
                    "unscheduled": 1,
                    "scheduled": 1,
                    "sent": 1,
                    "failed": 1,
                    "canceled": 1,
                },
                "findings": [
                    {"name": "가", "category": "간", "level": "HIGH"},
                    {"name": "나", "category": "간", "level": "HIGH"},
                    {"name": "다", "category": "간", "level": "MEDIUM"},
                    {"name": "마", "category": "간", "level": "MEDIUM"},
                    {"name": "바", "category": "간", "level": "MEDIUM"},
                    {"name": "라", "category": "간", "level": "LOW"},
                ],
                "accountName": "이검토",
            }
        ],
        "pageData": {"page": 1, "pages": 1, "size": 50, "total": 1},
        "tabCounts": {"ALL": 1, "CLASSIFY": 0, "REVIEW": 1, "SEND": 1},
        "chipCounts": {
            "REGISTERED": 0,
            "CLASSIFYING": 0,
            "CLASSIFY_FAILED": 0,
            "REVIEW_REQUIRED": 1,
            "REVIEWED": 0,
            "UNSCHEDULED": 1,
            "SCHEDULED": 1,
            "SENT": 1,
            "FAILED": 1,
            "CANCELED": 1,
        },
        "categoryCounts": [{"name": "간", "count": 1}, {"name": "혈액", "count": 0}],
    }


async def _given_stages(center: CheckupCenter) -> dict[str, CheckupResult]:
    """상태마다 한 명."""
    checkup = await _checkup("CH10")
    results = {
        name: await _given_result(center, evaluation_state=state)
        for name, state in {
            "sent": EvaluationState.ALL_SENT,
            "failed": EvaluationState.SENDING,
            "pending": EvaluationState.AI_SUCCESS,
            "unresolved": EvaluationState.AI_FAILURE,
            "processing": EvaluationState.AI_PROCESSING,
            "registered": EvaluationState.REGISTERED,
        }.items()
    }
    await _item(results["sent"], checkup, send=_Send.SENT)
    await _item(results["failed"], checkup, send=_Send.FAILED)
    await _item(results["pending"], checkup, review=_PENDING)
    # AI 가 모든 검사를 판정하지 못한 분류실패는 직접 분류할 수 있어 검토 탭에도 보인다
    await _item(results["unresolved"], checkup, None, review=_PENDING)
    await _event(
        results["unresolved"], EvaluationEventType.CLASSIFY_FAILED, reason="ALL_UNRESOLVED"
    )
    for name in ("unresolved", "processing"):
        await create_checkup_result_detail(checkup_result=results[name], small_checkup=checkup)
    return results


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        (
            {},
            ["registered", "processing", "unresolved", "pending", "failed", "sent"],
        ),
        ({"tab": "CLASSIFY"}, ["registered", "processing", "unresolved"]),
        ({"tab": "REVIEW"}, ["pending", "unresolved", "failed", "sent"]),
        ({"tab": "SEND"}, ["failed", "sent"]),
        ({"tab": "REVIEW", "chip": "REVIEWED"}, ["failed", "sent"]),
        ({"tab": "SEND", "chip": "SENT"}, ["sent"]),
        ({"chip": "CLASSIFYING"}, ["processing"]),
    ],
)
async def test_list_evaluations_filters_and_sorts_by_tab_and_chip(
    client: AsyncClient, params: dict[str, str], expected: list[str]
) -> None:
    results = await _given_stages(await create_checkup_center())
    names = {result.id: name for name, result in results.items()}

    data = await _list(client, await _admin_headers(client), **params)

    assert [names[id_] for id_ in _ids(data)] == expected
    assert data["pageData"]["total"] == len(expected)
    # 탭과 칩의 건수는 고른 탭·칩과 관계없이 같다
    assert data["tabCounts"] == {"ALL": 6, "CLASSIFY": 3, "REVIEW": 4, "SEND": 2}
    assert data["chipCounts"] == {
        "REGISTERED": 1,
        "CLASSIFYING": 1,
        "CLASSIFY_FAILED": 1,
        "REVIEW_REQUIRED": 2,
        "REVIEWED": 2,
        "UNSCHEDULED": 0,
        "SCHEDULED": 0,
        "SENT": 1,
        "FAILED": 1,
        "CANCELED": 0,
    }


async def test_list_evaluations_leaves_out_results_without_target_items(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    # 결과등록은 AI 에 보내기 전이라 판정할 검사가 없어도 보인다
    registered = await _given_result(center, evaluation_state=EvaluationState.REGISTERED)
    for state in (
        EvaluationState.AI_PROCESSING,
        EvaluationState.AI_FAILURE,
        EvaluationState.AI_SUCCESS,
    ):
        await create_checkup_result_detail(
            checkup_result=await _given_result(center, evaluation_state=state)
        )

    data = await _list(client, await _admin_headers(client))

    assert _ids(data) == [registered.id]
    assert data["tabCounts"]["ALL"] == 1


async def test_list_evaluations_hides_previous_judgments_while_classifying(
    client: AsyncClient,
) -> None:
    result = await _given_result(
        await create_checkup_center(), evaluation_state=EvaluationState.AI_PROCESSING
    )
    checkup = await _checkup("CH10")
    await _item(result, checkup, send=_Send.SENT, send_round=1)
    await create_checkup_result_detail(checkup_result=result, small_checkup=checkup)

    [item] = (await _list(client, await _admin_headers(client)))["items"]

    assert (item["patientState"], item["findings"], item["reviewRequiredCount"]) == (
        "CLASSIFYING",
        [],
        0,
    )
    assert set(item["sendCount"].values()) == {0}


async def test_list_evaluations_category_needs_finding_that_matches_chip(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    # 화면 순서는 정렬 순서를 따른다
    heart = await _checkup("CH10", category="심장", order=2)
    liver = await _checkup("CH11", category="간", order=1)
    both, normal, liver_only = [
        await _given_result(center, evaluation_state=EvaluationState.SENDING) for _ in range(3)
    ]
    await _item(both, heart, send=_Send.SENT)
    await _item(both, liver, send=_Send.SCHEDULED)
    # 정상 판정은 카테고리에 들지 않는다
    await _item(normal, heart, _LOW, send=_Send.SENT)
    await _item(liver_only, liver, _MEDIUM, send=_Send.SENT)
    headers = await _admin_headers(client)

    everyone = await _list(client, headers, categories=["심장"])
    either = await _list(client, headers, categories=["심장", "간"])
    sent = await _list(client, headers, tab="SEND", chip="SENT", categories=["간"])

    assert _ids(everyone) == [both.id]
    assert _ids(either) == [both.id, liver_only.id]
    assert _ids(sent) == [liver_only.id]
    # 카테고리 건수는 고른 카테고리와 관계없이 탭과 칩만 본다
    assert everyone["categoryCounts"] == [{"name": "간", "count": 2}, {"name": "심장", "count": 1}]
    assert sent["categoryCounts"] == [{"name": "간", "count": 1}, {"name": "심장", "count": 1}]
    assert everyone["tabCounts"]["ALL"] == 3


async def test_list_evaluations_unknown_category_returns_400(client: AsyncClient) -> None:
    await _checkup("CH10", category="간")

    response = await client.get(
        _URL, headers=await _admin_headers(client), params={"categories": ["간", "모름"]}
    )

    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["code"], error["details"]) == (
        "EVALUATION_CATEGORY_NOT_FOUND",
        [{"categories": ["모름"]}],
    )


async def test_list_evaluations_same_priority_orders_by_edited_at_checkup_date_id(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    first = await _given_result(center)
    second = await _given_result(center)
    later_checkup = await _given_result(center, checkup_date=_DAY_START + timedelta(days=1))
    later_edit = await _given_result(center, edited_at=_DAY_START + timedelta(hours=1))
    headers = await _admin_headers(client)

    everyone = await _list(client, headers)
    page = await _list(client, headers, page=2, size=3)

    assert _ids(everyone) == [later_edit.id, later_checkup.id, first.id, second.id]
    assert _ids(page) == [second.id]
    assert page["pageData"] == {"page": 2, "pages": 2, "size": 3, "total": 4}


async def test_list_evaluations_hides_writer_outside_accessible_centers(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    viewer = await create_account(account_role=AccountRole.USER, center_id=center.id)
    by_admin, by_viewer, by_nobody = [await _given_result(center) for _ in range(3)]
    await _event(
        by_admin, EvaluationEventType.REVIEWED, await create_account(account_role=AccountRole.ADMIN)
    )
    await _event(by_viewer, EvaluationEventType.CANCELED, viewer)

    data = await _list(client, await _headers(client, viewer))

    assert {item["id"]: item["accountName"] for item in data["items"]} == {
        by_admin.id: None,
        by_viewer.id: viewer.name,
        by_nobody.id: None,
    }


async def test_list_evaluations_chip_not_in_tab_returns_400(client: AsyncClient) -> None:
    response = await client.get(
        _URL, headers=await _admin_headers(client), params={"tab": "REVIEW", "chip": "SENT"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_evaluations_created_period_uses_evaluation_edited_at_in_kst(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    first = await _given_result(center, edited_at=_DAY_START)
    last = await _given_result(center, edited_at=_DAY_START + timedelta(days=1, seconds=-1))
    await _given_result(center, edited_at=_DAY_START - timedelta(seconds=1))
    await _given_result(center, edited_at=_DAY_START + timedelta(days=1))
    # 다른 화면의 수정 시각은 보지 않는다
    other = await _given_result(center, edited_at=_DAY_START - timedelta(days=3))
    await CheckupResultDispatch.filter(checkup_result_id=other.id).update(last_edited_at=_DAY_START)

    data = await _list(client, await _admin_headers(client))

    assert sorted(_ids(data)) == [first.id, last.id]


async def test_list_evaluations_created_period_without_edited_at_uses_created_at(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    checkup_result = await _given_result(center, edited_at=None)
    today = datetime.now(KST).date()

    data = await _list(
        client,
        await _admin_headers(client),
        startDate=(today - timedelta(days=1)).isoformat(),
        endDate=(today + timedelta(days=1)).isoformat(),
    )

    assert _ids(data) == [checkup_result.id]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result.id)
    assert data["items"][0]["editedAt"] == to_kst(dispatch.created_at).isoformat(timespec="seconds")


async def test_list_evaluations_done_at_period_uses_checkup_date(client: AsyncClient) -> None:
    center = await create_checkup_center()
    same_day = await _given_result(center, checkup_date=_DAY_START, edited_at=None)
    await _given_result(center, checkup_date=_DAY_START + timedelta(days=1))
    await _given_result(center, checkup_date=_DAY_START - timedelta(days=1))

    data = await _list(client, await _admin_headers(client), dateType="DONE_AT")

    assert _ids(data) == [same_day.id]


async def test_list_evaluations_default_period_is_last_90_days(client: AsyncClient) -> None:
    center = await create_checkup_center()
    now = datetime.now(UTC)
    recent = await _given_result(center, edited_at=now - timedelta(days=89))
    await _given_result(center, edited_at=now - timedelta(days=92))

    response = await client.get(_URL, headers=await _admin_headers(client))

    assert response.status_code == 200
    assert _ids(response.json()["data"]) == [recent.id]


async def test_list_evaluations_search_by_name_or_birthday(client: AsyncClient) -> None:
    center = await create_checkup_center()
    hong = await _given_result(center, name="홍길동", birthday=date(1980, 1, 2))
    kim = await _given_result(center, name="김철수", birthday=date(1990, 5, 6))
    headers = await _admin_headers(client)

    by_name = await _list(client, headers, search="길동")
    by_birthday = await _list(client, headers, search="1990-05")

    assert _ids(by_name) == [hong.id]
    assert _ids(by_birthday) == [kim.id]
    assert by_name["tabCounts"]["ALL"] == 1


async def test_list_evaluations_shows_all_checkup_types_and_filters_centers(
    client: AsyncClient,
) -> None:
    # 검진 타입을 종합으로 고정하지 않는다
    gangnam = await create_checkup_center(code="H00007")
    seocho = await create_checkup_center(code="H00008")
    national = await _given_result(gangnam, checkup_type=CheckupType.NATIONAL)
    total = await _given_result(gangnam)
    other_center = await _given_result(seocho)
    headers = await _admin_headers(client)

    all_types = await _list(client, headers)
    by_centers = await _list(client, headers, centerCodes=["H00008"])

    assert sorted(_ids(all_types)) == sorted([national.id, total.id, other_center.id])
    assert _ids(by_centers) == [other_center.id]


async def test_list_evaluations_hospital_center_scope_sees_own_center_only(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(code="H00007", group=group)
    other = await create_checkup_center(code="H00008", group=group)
    mine = await _given_result(own)
    await _given_result(other)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    headers = await _headers(client, account)

    data = await _list(client, headers)
    other_code = await _list(client, headers, centerCodes=["H00008"])

    assert _ids(data) == [mine.id]
    assert data["tabCounts"]["ALL"] == 1
    assert _ids(other_code) == []
    assert set(other_code["tabCounts"].values()) == {0}
    assert set(other_code["chipCounts"].values()) == {0}


async def test_list_evaluations_start_after_end_returns_400(client: AsyncClient) -> None:
    response = await client.get(
        _URL,
        headers=await _admin_headers(client),
        params={"startDate": "2026-12-02", "endDate": "2026-12-01"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_evaluations_unknown_value_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    # 화면이 쓰지 않는 조건은 받지 않는다
    unknown_param = await client.get(_URL, headers=headers, params={"checkupType": "TOTAL"})
    send_at = await client.get(_URL, headers=headers, params={"dateType": "SEND_AT"})
    unknown_tab = await client.get(_URL, headers=headers, params={"tab": "SENT"})

    assert unknown_param.status_code == 400
    assert send_at.status_code == 400
    assert unknown_tab.status_code == 400


async def test_list_evaluations_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_URL)

    assert response.status_code == 401


async def test_list_evaluations_records_search_access_log(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    headers = {
        **await _headers(client, account),
        "User-Agent": "Chrome/1",
        "X-Request-ID": "req-evaluation-1",
    }

    await _list(client, headers, tab="CLASSIFY", search="길동")

    saved = await AccessLog.get()
    assert (saved.account_id, saved.actor_type, saved.center_id, saved.action) == (
        account.id,
        AuditActorType.USER,
        own.id,
        AccessAction.SEARCH,
    )
    assert saved.checkup_result_id is None
    assert saved.detail is not None
    assert (
        saved.detail["tab"],
        saved.detail["search"],
        saved.detail["startDate"],
        saved.detail["endDate"],
    ) == ("CLASSIFY", "길동", _DAY, _DAY)
    assert (saved.user_agent, saved.request_id) == ("Chrome/1", "req-evaluation-1")


async def test_list_evaluations_rejected_query_records_nothing(client: AsyncClient) -> None:
    await client.get(
        _URL,
        headers=await _admin_headers(client),
        params={"startDate": "2026-12-02", "endDate": "2026-12-01"},
    )

    assert await AccessLog.all().count() == 0


async def test_list_admin_masks_name_and_birthday_but_searches_original(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    two_letters = await _given_result(center, name="김수", birthday=date(1990, 5, 6))
    await _given_result(center, name="홍길동")

    data = await _list(client, await _admin_headers(client), search="1990-05-06")

    assert _ids(data) == [two_letters.id]
    assert (data["items"][0]["targetName"], data["items"][0]["targetBirthday"]) == (
        "김*",
        "1990-**-**",
    )


async def test_list_hospital_user_shows_original_name_and_birthday(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    await _given_result(center, name="홍길동", birthday=date(1980, 1, 2))
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)

    data = await _list(client, await _headers(client, account))

    assert (data["items"][0]["targetName"], data["items"][0]["targetBirthday"]) == (
        "홍길동",
        "1980-01-02",
    )


async def test_list_admin_without_birthday_returns_null(client: AsyncClient) -> None:
    center = await create_checkup_center()
    checkup_result = await _given_result(center)
    await CheckupResult.filter(id=checkup_result.id).update(target_birthday=None)

    data = await _list(client, await _admin_headers(client))

    assert data["items"][0]["targetBirthday"] is None


async def test_list_without_search_records_no_access_log(client: AsyncClient) -> None:
    # 기간·상태만 바꾼 조회는 개인정보로 찾은 것이 아니라 남기지 않는다.
    center = await create_checkup_center()
    await _given_result(center)
    headers = await _admin_headers(client)

    await _list(client, headers, tab="CLASSIFY")
    await _list(client, headers, search="")

    assert await AccessLog.all().count() == 0
