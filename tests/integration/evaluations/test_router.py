"""유소견 현황 목록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType
from app.enums.checkup_results import (
    CheckupType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
    ReservationType,
)
from app.lib.timezones import KST, to_kst
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
)
from tests.logins import post_login

_URL = "/api/v1/evaluations"
# 기간을 정해 부르는 테스트가 쓰는 하루 (KST 2026-12-01)
_DAY = "2026-12-01"
_DAY_START = datetime(2026, 11, 30, 15, tzinfo=UTC)
_ZERO_COUNTS = {state.value: 0 for state in EvaluationState}
_EMPTY_SEND_INFO = {
    "sendDate": None,
    "sendCount": {"reserved": 0, "success": 0, "fail": 0, "cancel": 0, "unset": 0},
}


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
    evaluation_state: EvaluationState = EvaluationState.AI_SUCCESS,
    edited_at: datetime | None = _DAY_START,
    resv_type: ReservationType = ReservationType.WALK_IN,
    account: Account | None = None,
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
        account=account,
        resv_type=resv_type,
        target_phone="01012345678",
        evaluation_state=evaluation_state,
        evaluation_edited_at=edited_at,
    )
    return checkup_result


async def _dispatch_id(checkup_result: CheckupResult) -> int:
    dispatch_id: int = (await CheckupResultDispatch.get(checkup_result_id=checkup_result.id)).id
    return dispatch_id


async def _given_evaluation(
    checkup_result: CheckupResult, small_checkup: SmallCheckup, level: EvaluationLevel | None
) -> None:
    await CheckupResultEvaluation.create(
        dispatch_id=await _dispatch_id(checkup_result),
        small_checkup=small_checkup,
        level=level,
        origin_value="160",
        ai_ref_value="100 미만",
        ai_ref_unit="mg/dL",
    )


async def _given_schedule(
    checkup_result: CheckupResult,
    small_checkup: SmallCheckup,
    status: EvaluationSendStatus,
    send_date: date = date(2026, 12, 24),
) -> None:
    await CheckupResultEvaluationSendSchedule.create(
        dispatch_id=await _dispatch_id(checkup_result),
        small_checkup=small_checkup,
        send_date=send_date,
        status=status,
    )


async def _list(client: AsyncClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    query = {"startDate": _DAY, "endDate": _DAY, **params}
    response = await client.get(_URL, headers=headers, params=query)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


def _ids(data: dict[str, Any]) -> list[int]:
    return [item["id"] for item in data["items"]]


async def test_list_evaluations_returns_items_page_and_counts(client: AsyncClient) -> None:
    writer = await create_account(account_role=AccountRole.ADMIN)
    center = await create_checkup_center(code="H00007", name_kor="강남센터")
    middle = await create_middle_checkup(
        code="EX1", name="지질", large_checkup=await create_large_checkup(code="CA1", name="혈액")
    )
    hdl = await create_small_checkup(code="CH10", name="HDL 콜레스테롤", middle_checkup=middle)
    ldl = await create_small_checkup(code="CH11", name="LDL 콜레스테롤", middle_checkup=middle)
    unjudged = await create_small_checkup(code="CH12", middle_checkup=middle)
    checkup_result = await _given_result(
        center,
        checkup_type=CheckupType.RECRUIT,
        evaluation_state=EvaluationState.SENDING,
        account=writer,
    )
    await _given_evaluation(checkup_result, hdl, EvaluationLevel.HIGH)
    await _given_evaluation(checkup_result, ldl, EvaluationLevel.LOW)
    # AI 가 판정하지 못한 항목은 목록에 넣지 않는다
    await _given_evaluation(checkup_result, unjudged, None)
    await _given_schedule(checkup_result, hdl, EvaluationSendStatus.RESERVED)

    data = await _list(client, await _admin_headers(client))

    assert data == {
        "items": [
            {
                "id": checkup_result.id,
                "resvType": "WALK_IN",
                "checkupType": "RECRUIT",
                "centerCode": "H00007",
                "centerName": "강남센터",
                "targetName": "홍*동",
                "targetBirthday": "1980-**-**",
                "targetGender": 2,
                "checkupDate": "2026-12-01",
                "isThirdParty": True,
                "evaluationState": "SENDING",
                "isChangedAfterConfirm": False,
                "editedAt": "2026-12-01T00:00:00+09:00",
                "accountName": writer.name,
                "evaluations": [
                    {
                        "smallCheckupCode": "CH10",
                        "smallCheckupName": "HDL 콜레스테롤",
                        "middleCheckupCode": "EX1",
                        "middleCheckupName": "지질",
                        "largeCheckupCode": "CA1",
                        "largeCheckupName": "혈액",
                        "level": "HIGH",
                        "originValue": "160",
                        "aiRefValue": "100 미만",
                        "aiRefUnit": "mg/dL",
                    },
                    {
                        "smallCheckupCode": "CH11",
                        "smallCheckupName": "LDL 콜레스테롤",
                        "middleCheckupCode": "EX1",
                        "middleCheckupName": "지질",
                        "largeCheckupCode": "CA1",
                        "largeCheckupName": "혈액",
                        "level": "LOW",
                        "originValue": "160",
                        "aiRefValue": "100 미만",
                        "aiRefUnit": "mg/dL",
                    },
                ],
                "sendInfo": {
                    "sendDate": "2026-12-24",
                    "sendCount": {"reserved": 1, "success": 0, "fail": 0, "cancel": 0, "unset": 1},
                },
            }
        ],
        "pageData": {"page": 1, "pages": 1, "size": 50, "total": 1},
        "evaluationStateCounts": {**_ZERO_COUNTS, "SENDING": 1},
    }


async def test_list_evaluations_shows_changed_after_confirm(client: AsyncClient) -> None:
    center = await create_checkup_center()
    changed = await _given_result(center, evaluation_state=EvaluationState.AI_CONFIRM)
    other = await _given_result(center, evaluation_state=EvaluationState.AI_CONFIRM)
    await CheckupResultDispatch.filter(checkup_result_id=changed.id).update(
        is_changed_after_confirm=True
    )

    data = await _list(client, await _admin_headers(client))

    assert {item["id"]: item["isChangedAfterConfirm"] for item in data["items"]} == {
        changed.id: True,
        other.id: False,
    }


async def test_list_evaluations_send_info_counts_latest_row_per_item(client: AsyncClient) -> None:
    center = await create_checkup_center()
    first, second, third, fourth = [await create_small_checkup() for _ in range(4)]
    checkup_result = await _given_result(center, evaluation_state=EvaluationState.SENDING)
    for small_checkup in (first, second, third, fourth):
        await _given_evaluation(checkup_result, small_checkup, EvaluationLevel.HIGH)
    # 첫 항목: 24일 예약을 취소하고 26일로 다시 예약 → 지금은 예약 하나
    await _given_schedule(checkup_result, first, EvaluationSendStatus.CANCEL, date(2026, 12, 24))
    await _given_schedule(checkup_result, first, EvaluationSendStatus.RESERVED, date(2026, 12, 26))
    # 둘째 항목: 25일 예약 → 발송예정일은 예약 중인 날 가운데 가장 이른 25일
    await _given_schedule(checkup_result, second, EvaluationSendStatus.RESERVED, date(2026, 12, 25))
    # 셋째 항목: 20일에 발송 성공. 끝난 줄의 날짜는 발송예정일에 넣지 않는다
    await _given_schedule(checkup_result, third, EvaluationSendStatus.SUCCESS, date(2026, 12, 20))

    data = await _list(client, await _admin_headers(client))

    assert data["items"][0]["sendInfo"] == {
        "sendDate": "2026-12-25",
        "sendCount": {"reserved": 2, "success": 1, "fail": 0, "cancel": 0, "unset": 1},
    }


async def test_list_evaluations_without_evaluations_returns_empty_send_info(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    await _given_result(center, evaluation_state=EvaluationState.REGISTERED, account=None)

    data = await _list(client, await _admin_headers(client))

    item = data["items"][0]
    assert (item["evaluations"], item["sendInfo"], item["accountName"]) == (
        [],
        _EMPTY_SEND_INFO,
        None,
    )


async def test_list_evaluations_orders_by_state_then_edited_at_then_id(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    later = _DAY_START + timedelta(hours=5)
    # 상태가 먼저다: 가장 늦게 고쳤어도 모두 발송은 맨 뒤
    all_sent = await _given_result(
        center, evaluation_state=EvaluationState.ALL_SENT, edited_at=later + timedelta(hours=1)
    )
    sending = await _given_result(center, evaluation_state=EvaluationState.SENDING)
    confirm = await _given_result(center, evaluation_state=EvaluationState.AI_CONFIRM)
    failure = await _given_result(center, evaluation_state=EvaluationState.AI_FAILURE)
    success_old = await _given_result(center, evaluation_state=EvaluationState.AI_SUCCESS)
    success_same = await _given_result(center, evaluation_state=EvaluationState.AI_SUCCESS)
    success_new = await _given_result(
        center, evaluation_state=EvaluationState.AI_SUCCESS, edited_at=later
    )
    processing = await _given_result(center, evaluation_state=EvaluationState.AI_PROCESSING)
    registered = await _given_result(center, evaluation_state=EvaluationState.REGISTERED)

    data = await _list(client, await _admin_headers(client))

    assert _ids(data) == [
        registered.id,
        processing.id,
        success_new.id,
        success_old.id,
        success_same.id,
        failure.id,
        confirm.id,
        sending.id,
        all_sent.id,
    ]


async def test_list_evaluations_state_filter_keeps_counts(client: AsyncClient) -> None:
    center = await create_checkup_center()
    confirm = await _given_result(center, evaluation_state=EvaluationState.AI_CONFIRM)
    await _given_result(center, evaluation_state=EvaluationState.AI_SUCCESS)
    await _given_result(center, evaluation_state=EvaluationState.AI_SUCCESS)

    data = await _list(client, await _admin_headers(client), evaluationState="AI_CONFIRM")

    assert _ids(data) == [confirm.id]
    assert data["pageData"]["total"] == 1
    # 상태별 건수는 유소견 상태 필터를 빼고 센다
    assert data["evaluationStateCounts"] == {**_ZERO_COUNTS, "AI_SUCCESS": 2, "AI_CONFIRM": 1}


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
    assert by_name["evaluationStateCounts"]["AI_SUCCESS"] == 1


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


async def test_list_evaluations_small_checkup_codes_keeps_high_only(client: AsyncClient) -> None:
    center = await create_checkup_center()
    hdl = await create_small_checkup(code="CH10")
    ldl = await create_small_checkup(code="CH11")
    other = await create_small_checkup(code="CH12")
    high_hdl = await _given_result(center)
    await _given_evaluation(high_hdl, hdl, EvaluationLevel.HIGH)
    # 여러 판정이 걸려도 한 줄이다
    high_both = await _given_result(center)
    await _given_evaluation(high_both, hdl, EvaluationLevel.HIGH)
    await _given_evaluation(high_both, ldl, EvaluationLevel.HIGH)
    medium_ldl = await _given_result(center)
    await _given_evaluation(medium_ldl, ldl, EvaluationLevel.MEDIUM)
    high_other = await _given_result(center)
    await _given_evaluation(high_other, other, EvaluationLevel.HIGH)

    data = await _list(client, await _admin_headers(client), smallCheckupCodes=["CH10", "CH11"])

    assert sorted(_ids(data)) == sorted([high_hdl.id, high_both.id])
    assert data["evaluationStateCounts"]["AI_SUCCESS"] == 2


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
    assert data["evaluationStateCounts"]["AI_SUCCESS"] == 1
    assert _ids(other_code) == []
    assert other_code["evaluationStateCounts"] == _ZERO_COUNTS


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
    unknown_state = await client.get(_URL, headers=headers, params={"evaluationState": "3"})

    assert unknown_param.status_code == 400
    assert send_at.status_code == 400
    assert unknown_state.status_code == 400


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

    await _list(client, headers, evaluationState="AI_CONFIRM", search="길동")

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
        saved.detail["evaluationState"],
        saved.detail["search"],
        saved.detail["startDate"],
        saved.detail["endDate"],
    ) == ("AI_CONFIRM", "길동", _DAY, _DAY)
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

    await _list(client, headers, evaluationState="AI_CONFIRM")
    await _list(client, headers, search="")

    assert await AccessLog.all().count() == 0
