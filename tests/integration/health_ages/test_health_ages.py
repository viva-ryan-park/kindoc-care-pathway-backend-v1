"""부위별 건강나이 통합 테스트 — 등록·수정·보고서 조회 요청부터 DB 까지."""

from typing import Any

import pytest
from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultHealthAge,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_items import SmallCheckupValueType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria
from tests.integration.conftest import FakeHealthAge, FakeInnerpink, health_age
from tests.logins import post_login

_RESULT_URL = "/api/v1/checkup-results"
_REPORT_URL = "/api/v1/follow-up-reports"


@pytest.fixture
async def center() -> CheckupCenter:
    small_checkup = await create_small_checkup(
        code="CH131", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL
    )
    await create_small_checkup_criteria(small_checkup=small_checkup)
    return await create_checkup_center(code="H00007")


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _hospital_headers(client: AsyncClient, center: CheckupCenter) -> dict[str, str]:
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    return await _headers(client, account)


def _body(**fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "targetName": "홍길동",
        "targetGender": 1,
        "targetBirthday": "1980-01-02",
        "targetPhone": "01012345678",
        "isThirdParty": True,
        "centerCode": "H00007",
        "checkupType": "TOTAL",
        "checkupDate": "2026-12-01",
        "details": [{"smallCheckupCode": "CH131", "value": "35"}],
        "hospitalSummary": None,
    }
    return body | fields


async def _register(client: AsyncClient, headers: dict[str, str]) -> int:
    response = await client.post(_RESULT_URL, json=_body(), headers=headers)
    assert response.status_code == 201, response.text
    checkup_result_id: int = response.json()["data"]["id"]
    return checkup_result_id


async def _update(
    client: AsyncClient, headers: dict[str, str], checkup_result_id: int, **fields: Any
) -> None:
    response = await client.put(
        f"{_RESULT_URL}/{checkup_result_id}", json=_body(**fields), headers=headers
    )
    assert response.status_code == 200, response.text


async def _report_ages(
    client: AsyncClient, headers: dict[str, str], checkup_result_id: int
) -> dict[str, float]:
    response = await client.get(f"{_REPORT_URL}/{checkup_result_id}", headers=headers)
    assert response.status_code == 200, response.text
    return {item["organ"]: item["healthAge"] for item in response.json()["data"]["healthAges"]}


async def _saved_ages(checkup_result_id: int) -> dict[str, float]:
    rows = await CheckupResultHealthAge.filter(checkup_result_id=checkup_result_id)
    return {row.organ.value: row.health_age for row in rows}


async def test_create_checkup_result_saves_health_ages_after_enqueue(
    client: AsyncClient,
    center: CheckupCenter,
    innerpink: FakeInnerpink,
    health_age_server: FakeHealthAge,
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.organs = {
        "hepato": health_age(50.1, rank=37, best_age=-8),
        "adipose": health_age(51.2),
        # 건강나이가 없으면 비어 있는 부위다
        "cardio": health_age(None),
    }

    checkup_result_id = await _register(client, headers)

    assert innerpink.paths() == ["/queue/enqueue"]
    rows = await CheckupResultHealthAge.filter(checkup_result_id=checkup_result_id).order_by("id")
    assert [
        (row.organ, row.health_age, row.peer_rank, row.best_age_difference) for row in rows
    ] == [("ADIPOSE", 51.2, None, None), ("HEPATO", 50.1, 37, -8)]


async def test_health_age_request_has_values_without_identity(
    client: AsyncClient,
    center: CheckupCenter,
    innerpink: FakeInnerpink,
    health_age_server: FakeHealthAge,
) -> None:
    await _register(client, await _hospital_headers(client, center))

    [request] = health_age_server.requests
    assert (request.method, request.url.path) == ("POST", "/apis/health-age")
    assert (
        request.headers["Authorization"] == "integration-test-only-innerpink-key"
    )  # pragma: allowlist secret
    sent = FakeInnerpink(requests=[request]).body()
    # 결과 값은 큐 등록에 보낸 것에서 판정에 쓰는 값만 뺀 것이고, 이름·센터·검진 결과 키는 없다
    queue_details = innerpink.body()["checkup_details"]
    evaluation_names = {
        "is_evaluation_use",
        "evaluation_name",
        "evaluation_group",
        "evaluation_sub_group",
        "evaluation_ranges",
    }
    assert all(evaluation_names <= set(detail) for detail in queue_details)
    assert sent == {
        "birthday": "1980-01-02",
        "gender": 1,
        "checkup_date": "2026-12-01",
        "checkup_details": [
            {name: value for name, value in detail.items() if name not in evaluation_names}
            for detail in queue_details
        ],
    }
    assert sent["checkup_details"][0]["small_checkup_code"] == "CH131"


@pytest.mark.parametrize("status_code", [401, 422, 500, 503])
async def test_create_checkup_result_succeeds_when_health_age_fails(
    client: AsyncClient,
    center: CheckupCenter,
    health_age_server: FakeHealthAge,
    status_code: int,
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.status_code = status_code
    health_age_server.organs = {"hepato": health_age(50.0)}

    checkup_result_id = await _register(client, headers)

    assert await _saved_ages(checkup_result_id) == {}
    # 보고서를 열 때도 실패하면 비운 채로 열린다
    assert await _report_ages(client, headers, checkup_result_id) == {}


async def test_get_follow_up_report_fills_only_missing_organs(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.organs = {"hepato": health_age(50.0)}
    checkup_result_id = await _register(client, headers)
    # 처음에는 신장 모델이 응답하지 못했다. 이미 받은 간은 바뀌지 않아야 한다
    health_age_server.organs = {"hepato": health_age(99.0), "nephro": health_age(45.0)}

    ages = await _report_ages(client, headers, checkup_result_id)

    assert ages == {"NEPHRO": 45.0, "HEPATO": 50.0}
    assert list(ages) == ["NEPHRO", "HEPATO"]
    assert await _saved_ages(checkup_result_id) == {"HEPATO": 50.0, "NEPHRO": 45.0}


async def test_get_follow_up_report_does_not_request_when_all_organs_saved(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.organs = {
        name: health_age(50.0)
        for name in ("osteo", "adipose", "nephro", "pulmo", "hepato", "cardio")
    }
    checkup_result_id = await _register(client, headers)

    ages = await _report_ages(client, headers, checkup_result_id)

    assert list(ages) == ["OSTEO", "ADIPOSE", "NEPHRO", "PULMO", "HEPATO", "CARDIO"]
    assert len(health_age_server.requests) == 1


async def test_get_follow_up_report_without_access_reason_does_not_request(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    checkup_result_id = await _register(client, await _hospital_headers(client, center))
    admin = await create_account(account_role=AccountRole.ADMIN)
    health_age_server.requests.clear()

    response = await client.get(
        f"{_REPORT_URL}/{checkup_result_id}", headers=await _headers(client, admin)
    )

    assert response.status_code == 403
    assert (health_age_server.requests, await AccessLog.all().count()) == ([], 0)


@pytest.mark.parametrize(
    "changed",
    [
        {"details": [{"smallCheckupCode": "CH131", "value": "99"}]},
        {"targetBirthday": "1981-01-02"},
        {"targetGender": 2},
        {"checkupDate": "2026-12-02"},
    ],
)
async def test_update_checkup_result_replaces_health_ages(
    client: AsyncClient,
    center: CheckupCenter,
    health_age_server: FakeHealthAge,
    changed: dict[str, Any],
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.organs = {"hepato": health_age(50.0), "nephro": health_age(45.0)}
    checkup_result_id = await _register(client, headers)
    health_age_server.organs = {"hepato": health_age(60.0)}

    await _update(client, headers, checkup_result_id, **changed)

    assert await _saved_ages(checkup_result_id) == {"HEPATO": 60.0}


async def test_update_checkup_result_leaves_no_old_health_age_when_request_fails(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.organs = {"hepato": health_age(50.0)}
    checkup_result_id = await _register(client, headers)
    health_age_server.status_code = 503

    await _update(
        client,
        headers,
        checkup_result_id,
        details=[{"smallCheckupCode": "CH131", "value": "99"}],
    )

    assert await _saved_ages(checkup_result_id) == {}


async def test_update_checkup_result_keeps_health_ages_when_values_are_same(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    health_age_server.organs = {"hepato": health_age(50.0)}
    checkup_result_id = await _register(client, headers)
    health_age_server.organs = {"hepato": health_age(60.0)}

    await _update(
        client, headers, checkup_result_id, targetName="김철수", hospitalSummary="재검 필요"
    )

    assert await _saved_ages(checkup_result_id) == {"HEPATO": 50.0}


async def test_health_age_computed_from_old_values_is_not_saved(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    checkup_result_id = await _register(client, headers)
    health_age_server.organs = {"hepato": health_age(50.0)}

    async def update_meanwhile() -> None:
        # 보고서를 여는 요청이 답을 기다리는 사이에 검사값을 고친다. 고친 쪽은 받지 못했다
        health_age_server.before_response = None
        health_age_server.status_code = 503
        await _update(
            client,
            headers,
            checkup_result_id,
            details=[{"smallCheckupCode": "CH131", "value": "99"}],
        )
        health_age_server.status_code = 200

    health_age_server.before_response = update_meanwhile

    ages = await _report_ages(client, headers, checkup_result_id)

    assert ages == {}
    assert await _saved_ages(checkup_result_id) == {}


async def test_health_age_filled_twice_at_once_is_saved_once(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    checkup_result_id = await _register(client, headers)
    health_age_server.organs = {"hepato": health_age(50.0)}

    async def open_meanwhile() -> None:
        health_age_server.before_response = None
        await _report_ages(client, headers, checkup_result_id)

    health_age_server.before_response = open_meanwhile

    assert await _report_ages(client, headers, checkup_result_id) == {"HEPATO": 50.0}


async def test_health_age_is_not_requested_without_birthday(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    checkup_result_id = await _register(client, headers)
    await CheckupResult.filter(id=checkup_result_id).update(target_birthday=None)
    health_age_server.requests.clear()

    assert await _report_ages(client, headers, checkup_result_id) == {}
    assert health_age_server.requests == []


async def test_health_age_request_skips_deleted_small_checkup(
    client: AsyncClient, center: CheckupCenter, health_age_server: FakeHealthAge
) -> None:
    headers = await _hospital_headers(client, center)
    checkup_result_id = await _register(client, headers)
    await CheckupResultDetail.create(
        checkup_result_id=checkup_result_id, small_checkup=None, value="7"
    )

    await _report_ages(client, headers, checkup_result_id)

    sent = FakeInnerpink(requests=health_age_server.requests).body()
    assert [detail["small_checkup_code"] for detail in sent["checkup_details"]] == ["CH131"]


async def test_health_age_is_skipped_without_server_url(
    client: AsyncClient, center: CheckupCenter
) -> None:
    # 로컬처럼 결과 화면 서버 주소가 없다
    headers = await _hospital_headers(client, center)
    checkup_result_id = await _register(client, headers)

    assert await _report_ages(client, headers, checkup_result_id) == {}
