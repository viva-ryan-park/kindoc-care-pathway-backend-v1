"""검진 결과 목록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4

from httpx import AsyncClient

from app.db.models import AccessLog, Account, CheckupCenter, CheckupResult, CheckupResultDispatch
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_results import CheckupType, ReservationType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.logins import post_login

_URL = "/api/v1/checkup-results"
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
    edited_at: datetime = _DAY_START,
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
        last_edited_at=edited_at,
    )
    return checkup_result


async def _list(client: AsyncClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    query = {"startDate": _DAY, "endDate": _DAY, **params}
    response = await client.get(_URL, headers=headers, params=query)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


def _ids(data: dict[str, Any]) -> list[int]:
    return [item["id"] for item in data["items"]]


async def test_list_checkup_results_returns_items_and_page(client: AsyncClient) -> None:
    writer = await create_account(account_role=AccountRole.ADMIN)
    center = await create_checkup_center(code="H00007", name_kor="강남센터")
    checkup_result = await _given_result(center, checkup_type=CheckupType.RECRUIT, account=writer)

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
                "editedAt": "2026-12-01T00:00:00+09:00",
                "accountName": writer.name,
            }
        ],
        "pageData": {"page": 1, "pages": 1, "size": 50, "total": 1},
    }


async def test_list_checkup_results_orders_by_edited_at_then_id(client: AsyncClient) -> None:
    center = await create_checkup_center()
    old = await _given_result(center)
    same = await _given_result(center)
    new = await _given_result(center, edited_at=_DAY_START + timedelta(hours=5))

    data = await _list(client, await _admin_headers(client))

    assert _ids(data) == [new.id, old.id, same.id]


async def test_list_checkup_results_removed_summary_state_filter_returns_400(
    client: AsyncClient,
) -> None:
    response = await client.get(
        _URL, params={"summaryState": "REGISTERED"}, headers=await _admin_headers(client)
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_checkup_results_created_period_uses_edited_at_in_kst(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    first = await _given_result(center, edited_at=_DAY_START)
    last = await _given_result(center, edited_at=_DAY_START + timedelta(days=1, seconds=-1))
    await _given_result(center, edited_at=_DAY_START - timedelta(seconds=1))
    await _given_result(center, edited_at=_DAY_START + timedelta(days=1))

    data = await _list(client, await _admin_headers(client))

    assert sorted(_ids(data)) == [first.id, last.id]


async def test_list_checkup_results_done_at_period_uses_checkup_date(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    long_ago = _DAY_START - timedelta(days=9)
    same_day = await _given_result(center, checkup_date=_DAY_START, edited_at=long_ago)
    await _given_result(center, checkup_date=_DAY_START + timedelta(days=1))
    await _given_result(center, checkup_date=_DAY_START - timedelta(days=1))

    data = await _list(client, await _admin_headers(client), dateType="DONE_AT")

    assert _ids(data) == [same_day.id]


async def test_list_checkup_results_default_period_is_last_90_days(client: AsyncClient) -> None:
    center = await create_checkup_center()
    now = datetime.now(UTC)
    recent = await _given_result(center, edited_at=now - timedelta(days=89))
    await _given_result(center, edited_at=now - timedelta(days=92))

    response = await client.get(_URL, headers=await _admin_headers(client))

    assert response.status_code == 200
    assert _ids(response.json()["data"]) == [recent.id]


async def test_list_checkup_results_search_by_name_or_birthday(client: AsyncClient) -> None:
    center = await create_checkup_center()
    hong = await _given_result(center, name="홍길동", birthday=date(1980, 1, 2))
    kim = await _given_result(center, name="김철수", birthday=date(1990, 5, 6))
    headers = await _admin_headers(client)

    by_name = await _list(client, headers, search="길동")
    by_birthday = await _list(client, headers, search="1990-05")

    assert _ids(by_name) == [hong.id]
    assert _ids(by_birthday) == [kim.id]


async def test_list_checkup_results_filters_type_and_center_codes(
    client: AsyncClient,
) -> None:
    gangnam = await create_checkup_center(code="H00007")
    seocho = await create_checkup_center(code="H00008")
    recruit = await _given_result(gangnam, checkup_type=CheckupType.RECRUIT)
    other_center = await _given_result(seocho)
    headers = await _admin_headers(client)

    by_type = await _list(client, headers, checkupType="RECRUIT")
    by_centers = await _list(client, headers, centerCodes=["H00008"])

    assert _ids(by_type) == [recruit.id]
    assert _ids(by_centers) == [other_center.id]


async def test_list_checkup_results_resv_type_query_returns_400(client: AsyncClient) -> None:
    # 예약 방식 조회 조건은 받지 않는다. 모르는 쿼리 이름처럼 거절한다
    headers = await _admin_headers(client)

    response = await client.get(_URL, params={"resvType": "ADOC"}, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_checkup_results_admin_sees_not_operating_center(client: AsyncClient) -> None:
    center = await create_checkup_center(is_operation=False)
    checkup_result = await _given_result(center)

    data = await _list(client, await _admin_headers(client))

    assert _ids(data) == [checkup_result.id]


async def test_list_checkup_results_hospital_center_scope_sees_own_center_only(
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
    assert _ids(other_code) == []


async def test_list_checkup_results_hospital_group_scope_sees_operating_group_centers(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(group=group, access_scope=CenterAccessScope.CENTER_GROUP)
    sibling = await create_checkup_center(group=group)
    closed = await create_checkup_center(group=group, is_operation=False)
    outside = await create_checkup_center()
    expected = [await _given_result(own), await _given_result(sibling)]
    await _given_result(closed)
    await _given_result(outside)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    data = await _list(client, await _headers(client, account))

    assert sorted(_ids(data)) == sorted(result.id for result in expected)


async def test_list_checkup_results_hospital_not_operating_own_center_sees_nothing(
    client: AsyncClient,
) -> None:
    own = await create_checkup_center(is_operation=False)
    await _given_result(own)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    data = await _list(client, await _headers(client, account))

    assert data["items"] == []
    assert data["pageData"]["total"] == 0


async def test_list_checkup_results_without_writer_returns_null_name(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await _given_result(center, account=None)

    data = await _list(client, await _admin_headers(client))

    assert data["items"][0]["accountName"] is None


async def test_list_checkup_results_start_after_end_returns_400(client: AsyncClient) -> None:
    response = await client.get(
        _URL,
        headers=await _admin_headers(client),
        params={"startDate": "2026-12-02", "endDate": "2026-12-01"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_checkup_results_unknown_param_returns_400(client: AsyncClient) -> None:
    response = await client.get(_URL, headers=await _admin_headers(client), params={"state": 1})

    assert response.status_code == 400


async def test_list_checkup_results_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_URL)

    assert response.status_code == 401


async def test_list_checkup_results_records_search_access_log(client: AsyncClient) -> None:
    own = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    headers = {
        **await _headers(client, account),
        "User-Agent": "Chrome/1",
        "X-Request-ID": "req-search-1",
    }

    await _list(client, headers, search="홍길동")

    saved = await AccessLog.get()
    assert (saved.account_id, saved.actor_type, saved.center_id, saved.action) == (
        account.id,
        AuditActorType.USER,
        own.id,
        AccessAction.SEARCH,
    )
    assert saved.checkup_result_id is None
    assert saved.detail is not None
    assert (saved.detail["search"], saved.detail["startDate"], saved.detail["endDate"]) == (
        "홍길동",
        _DAY,
        _DAY,
    )
    assert (saved.user_agent, saved.request_id) == ("Chrome/1", "req-search-1")
    assert saved.ip_address is not None


async def test_list_checkup_results_rejected_query_records_nothing(client: AsyncClient) -> None:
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
    # 기간·검진 타입만 바꾼 조회는 개인정보로 찾은 것이 아니라 남기지 않는다.
    center = await create_checkup_center()
    await _given_result(center)
    headers = await _admin_headers(client)

    await _list(client, headers, checkupType="TOTAL")
    await _list(client, headers, search="")

    assert await AccessLog.all().count() == 0
