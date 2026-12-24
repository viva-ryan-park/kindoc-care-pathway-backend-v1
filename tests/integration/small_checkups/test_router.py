"""소분류·해석 기준 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.db.models import (
    Account,
    AuditLog,
    LargeCheckup,
    MiddleCheckup,
    SmallCheckup,
    SmallCheckupCriteria,
    SmallCheckupEvaluationRange,
)
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from app.enums.checkup_results import EvaluationLevel
from app.lib.timezones import to_kst
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)
from tests.logins import post_login

_SMALL_URL = "/api/v1/small-checkups"


async def _login_headers(
    client: AsyncClient, *, account_role: AccountRole, center_id: int | None = None
) -> dict[str, str]:
    account = await create_account(account_role=account_role, center_id=center_id)
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", _SMALL_URL),
        ("GET", f"{_SMALL_URL}/1"),
        ("POST", _SMALL_URL),
        ("PATCH", f"{_SMALL_URL}/1"),
        ("PUT", f"{_SMALL_URL}/1/criteria"),
    ],
)
async def test_small_checkup_apis_no_token_returns_401(
    client: AsyncClient, method: str, url: str
) -> None:
    response = await client.request(method, url, json={})

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", _SMALL_URL),
        ("GET", f"{_SMALL_URL}/1"),
        ("POST", _SMALL_URL),
        ("PATCH", f"{_SMALL_URL}/1"),
        ("PUT", f"{_SMALL_URL}/1/criteria"),
    ],
)
async def test_small_checkup_apis_hospital_account_returns_403(
    client: AsyncClient, method: str, url: str
) -> None:
    headers = await _login_headers(
        client, account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )

    response = await client.request(method, url, json={"name": "기타"}, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_list_small_checkups_returns_items_with_conditions(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    middle = await create_middle_checkup(name="지질")
    target = await create_small_checkup(
        code="CH10", name="HDL 콜레스테롤", middle_checkup=middle, unit="mg/dL"
    )
    no_unit = await create_small_checkup(code="CH2", name="LDL 콜레스테롤", middle_checkup=middle)
    await create_small_checkup(code="CH3", name="중성지방", middle_checkup=middle)
    await create_small_checkup(
        code="CH4", name="콜레스테롤 비율", middle_checkup=middle, is_active=False
    )

    response = await client.get(
        _SMALL_URL,
        params={
            "largeCheckupId": middle.large_checkup_id,
            "middleCheckupId": middle.id,
            "search": "콜레",
            "isActive": "true",
        },
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "id": no_unit.id,
            "code": "CH2",
            "name": "LDL 콜레스테롤",
            "middleCheckup": {"id": middle.id, "name": "지질"},
            "unit": "",
            "isResultUse": True,
            "isEvaluationUse": False,
            "isActive": True,
        },
        {
            "id": target.id,
            "code": "CH10",
            "name": "HDL 콜레스테롤",
            "middleCheckup": {"id": middle.id, "name": "지질"},
            "unit": "mg/dL",
            "isResultUse": True,
            "isEvaluationUse": False,
            "isActive": True,
        },
    ]


async def test_list_small_checkups_middle_not_under_large_returns_empty(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    other_large = await create_large_checkup()

    response = await client.get(
        _SMALL_URL,
        params={"largeCheckupId": other_large.id, "middleCheckupId": small.middle_checkup_id},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_small_checkups_unknown_field_returns_400(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.get(_SMALL_URL, params={"page": 1}, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def _small_detail(
    small: SmallCheckup, middle: MiddleCheckup, large: LargeCheckup
) -> dict[str, object]:
    return {
        "id": small.id,
        "code": small.code,
        "name": small.name,
        "largeCheckup": {"id": large.id, "code": large.code, "name": large.name},
        "middleCheckup": {"id": middle.id, "code": middle.code, "name": middle.name},
        "unit": small.unit,
        "valueType": small.value_type,
        "isActive": small.is_active,
        "isResultUse": small.is_result_use,
        "isEvaluationUse": small.is_evaluation_use,
        "criteria": None,
        "evaluationRanges": [],
    }


async def test_get_small_checkup_returns_detail(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup(code="CA1", name="혈액")
    middle = await create_middle_checkup(code="EX10", name="지질", large_checkup=large)
    small = await create_small_checkup(
        code="CH12", name="HDL", middle_checkup=middle, unit="mg/dL", is_evaluation_use=True
    )

    response = await client.get(f"{_SMALL_URL}/{small.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": small.id,
        "code": "CH12",
        "name": "HDL",
        "largeCheckup": {"id": large.id, "code": "CA1", "name": "혈액"},
        "middleCheckup": {"id": middle.id, "code": "EX10", "name": "지질"},
        "unit": "mg/dL",
        "valueType": "STRING",
        "isActive": True,
        "isResultUse": True,
        "isEvaluationUse": True,
        "criteria": None,
        "evaluationRanges": [],
    }


async def test_get_small_checkup_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.get(f"{_SMALL_URL}/999999", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SMALL_CHECKUP_NOT_FOUND"


async def test_create_small_checkup_returns_201_and_records_audit(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup()
    middle = await create_middle_checkup(large_checkup=large)

    response = await client.post(
        _SMALL_URL,
        json={
            "code": " CH760 ",
            "name": " 새 검사 ",
            "middleCheckupId": middle.id,
            "unit": "mg/dL",
            "valueType": "UDECIMAL",
            "isResultUse": False,
        },
        headers=headers,
    )

    assert response.status_code == 201
    saved = await SmallCheckup.get(code="CH760")
    assert response.json()["data"] == {
        "id": saved.id,
        "code": "CH760",
        "name": "새 검사",
        "largeCheckup": {"id": large.id, "code": large.code, "name": large.name},
        "middleCheckup": {"id": middle.id, "code": middle.code, "name": middle.name},
        "unit": "mg/dL",
        "valueType": "UDECIMAL",
        "isActive": True,
        "isResultUse": False,
        "isEvaluationUse": False,
        "criteria": None,
        "evaluationRanges": [],
    }
    log = await AuditLog.get(action=AuditAction.SMALL_CHECKUP_CREATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.SMALL_CHECKUP, str(saved.id))
    assert log.after_value == {
        "code": "CH760",
        "name": "새 검사",
        "large_checkup_id": large.id,
        "middle_checkup_id": middle.id,
        "unit": "mg/dL",
        "value_type": "UDECIMAL",
        "is_active": True,
        "is_result_use": False,
    }


async def test_create_small_checkup_existing_code_returns_409(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(code="CH760")

    response = await client.post(
        _SMALL_URL,
        json={"code": "CH760", "name": "새 검사", "middleCheckupId": small.middle_checkup_id},
        headers=headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SMALL_CHECKUP_CODE_DUPLICATED"


async def test_create_small_checkup_unknown_middle_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.post(
        _SMALL_URL,
        json={"code": "CH760", "name": "새 검사", "middleCheckupId": 999999},
        headers=headers,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "MIDDLE_CHECKUP_NOT_FOUND"
    assert not await SmallCheckup.exists()


@pytest.mark.parametrize(
    "fields",
    [
        {"code": "CH0760"},
        {"code": "CH0"},
        {"code": "EX760"},
        {"code": "CH100000000"},
        {"name": "  "},
        {"name": "가" * 51},
        {"unit": "가" * 31},
        {"valueType": "FLOAT"},
        {"isEvaluationUse": True},
    ],
)
async def test_create_small_checkup_invalid_body_returns_400(
    client: AsyncClient, fields: dict[str, object]
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    middle = await create_middle_checkup()
    body: dict[str, object] = {"code": "CH760", "name": "새 검사", "middleCheckupId": middle.id}

    response = await client.post(_SMALL_URL, json=body | fields, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await SmallCheckup.exists()


async def test_update_small_checkup_move_middle_changes_large(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(name="HDL")
    new_large = await create_large_checkup()
    new_middle = await create_middle_checkup(large_checkup=new_large)

    response = await client.patch(
        f"{_SMALL_URL}/{small.id}",
        json={"middleCheckupId": new_middle.id, "name": "HDL-C", "isActive": False},
        headers=headers,
    )

    assert response.status_code == 200
    saved = await SmallCheckup.get(id=small.id)
    assert response.json()["data"] == _small_detail(saved, new_middle, new_large)
    assert (saved.name, saved.is_active, saved.large_checkup_id) == ("HDL-C", False, new_large.id)
    log = await AuditLog.get(action=AuditAction.SMALL_CHECKUP_UPDATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.SMALL_CHECKUP, str(small.id))
    assert log.before_value == {
        "name": "HDL",
        "middle_checkup_id": small.middle_checkup_id,
        "is_active": True,
        "large_checkup_id": small.large_checkup_id,
    }
    assert log.after_value == {
        "name": "HDL-C",
        "middle_checkup_id": new_middle.id,
        "is_active": False,
        "large_checkup_id": new_large.id,
    }


async def test_update_small_checkup_evaluation_item_name_change_returns_422(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(name="HDL", is_evaluation_use=True)
    new_middle = await create_middle_checkup()

    response = await client.patch(
        f"{_SMALL_URL}/{small.id}",
        json={"middleCheckupId": new_middle.id, "name": "HDL-C"},
        headers=headers,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SMALL_CHECKUP_EVALUATION_LOCKED"
    saved = await SmallCheckup.get(id=small.id)
    assert (saved.name, saved.middle_checkup_id) == ("HDL", small.middle_checkup_id)
    assert not await AuditLog.filter(action=AuditAction.SMALL_CHECKUP_UPDATED).exists()


async def test_update_small_checkup_evaluation_item_move_middle_returns_200(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(name="HDL", is_evaluation_use=True)
    new_middle = await create_middle_checkup()

    response = await client.patch(
        f"{_SMALL_URL}/{small.id}",
        json={"middleCheckupId": new_middle.id, "name": "HDL", "isActive": True},
        headers=headers,
    )

    assert response.status_code == 200
    saved = await SmallCheckup.get(id=small.id)
    assert (saved.middle_checkup_id, saved.large_checkup_id) == (
        new_middle.id,
        new_middle.large_checkup_id,
    )


@pytest.mark.parametrize("body", [{"code": "CH13"}, {"isEvaluationUse": True}])
async def test_update_small_checkup_locked_fields_returns_400(
    client: AsyncClient, body: dict[str, object]
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(code="CH12")

    response = await client.patch(f"{_SMALL_URL}/{small.id}", json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    saved = await SmallCheckup.get(id=small.id)
    assert (saved.code, saved.is_evaluation_use) == ("CH12", False)


@pytest.mark.parametrize(
    ("body", "error_code"),
    [({"name": "HDL"}, "SMALL_CHECKUP_NOT_FOUND"), ({"middleCheckupId": 999999}, None)],
)
async def test_update_small_checkup_unknown_target_returns_404(
    client: AsyncClient, body: dict[str, object], error_code: str | None
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    small_id = 999999 if error_code else small.id

    response = await client.patch(f"{_SMALL_URL}/{small_id}", json=body, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == (error_code or "MIDDLE_CHECKUP_NOT_FOUND")


# 판정 방식 3(min~max 정상)의 해석 기준 11칸.
_CRITERIA_BODY: dict[str, object] = {
    "maleMin": 40.0,
    "maleMax": 60.0,
    "femaleMin": 45.0,
    "femaleMax": 65.0,
    "graphMaleMin": 0.0,
    "graphMaleMax": 80.0,
    "graphFemaleMin": 0.0,
    "graphFemaleMax": 85.0,
    "basicGraphType": 2,
    "detailGraphType": 3,
    "isPositive": None,
}


_CRITERIA_REASON = "검사 장비 교체로 기준 조정"
# 해석 기준 바꾸기 요청 본문: 11칸과 사유.
_CRITERIA_REQUEST: dict[str, object] = {**_CRITERIA_BODY, "reason": _CRITERIA_REASON}


def _criteria_url(small_checkup_id: int) -> str:
    return f"{_SMALL_URL}/{small_checkup_id}/criteria"


async def test_get_small_checkup_with_criteria_returns_active_criteria(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=small, is_active=False)
    await client.put(_criteria_url(small.id), json=_CRITERIA_REQUEST, headers=headers)

    response = await client.get(f"{_SMALL_URL}/{small.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"]["criteria"] == _CRITERIA_BODY


async def test_get_small_checkup_returns_evaluation_ranges_in_level_order(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(is_evaluation_use=True)
    old_criteria = await create_small_checkup_criteria(small_checkup=small, is_active=False)
    criteria = await create_small_checkup_criteria(small_checkup=small)
    # 예전 해석 기준의 범위는 나오지 않는다
    await SmallCheckupEvaluationRange.create(
        small_checkup_criteria=old_criteria, evaluation_level=EvaluationLevel.LOW
    )
    for level, male_min, male_max, female_min, female_max, keywords in (
        (EvaluationLevel.HIGH, 30, None, 31, None, []),
        (EvaluationLevel.HIGH, None, 18.5, None, 17.5, []),
        (EvaluationLevel.MEDIUM, 25, 30, 26, 31, ["과체중", "저체중"]),
        (EvaluationLevel.LOW, 18.5, 25, 17.5, 26, []),
    ):
        await SmallCheckupEvaluationRange.create(
            small_checkup_criteria=criteria,
            evaluation_level=level,
            evaluation_male_min=male_min,
            evaluation_male_max=male_max,
            evaluation_female_min=female_min,
            evaluation_female_max=female_max,
            evaluation_keywords=keywords,
        )

    response = await client.get(f"{_SMALL_URL}/{small.id}", headers=headers)

    assert response.status_code == 200
    names = ("level", "maleMin", "maleMax", "femaleMin", "femaleMax", "keywords")
    expected: list[tuple[object, ...]] = [
        ("LOW", 18.5, 25.0, 17.5, 26.0, []),
        ("MEDIUM", 25.0, 30.0, 26.0, 31.0, ["과체중", "저체중"]),
        ("HIGH", None, 18.5, None, 17.5, []),
        ("HIGH", 30.0, None, 31.0, None, []),
    ]
    assert response.json()["data"]["evaluationRanges"] == [
        dict(zip(names, values, strict=True)) for values in expected
    ]


async def test_replace_criteria_first_time_returns_200_and_records_audit(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()

    response = await client.put(_criteria_url(small.id), json=_CRITERIA_REQUEST, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == _CRITERIA_BODY
    saved = await SmallCheckupCriteria.get(small_checkup_id=small.id)
    assert (saved.is_active, saved.male_max, saved.detail_graph_type) == (True, 60.0, 3)
    assert saved.reason == _CRITERIA_REASON
    log = await AuditLog.get(action=AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED)
    assert (log.actor_type, log.target_type, log.target_id) == (
        AuditActorType.ADMIN,
        AuditTargetType.SMALL_CHECKUP,
        str(small.id),
    )
    assert log.reason == _CRITERIA_REASON
    # 바꾼 관리자는 감사 기록의 행위자와 같은 계정이다.
    assert saved.account_id is not None
    assert saved.account_id == log.actor_account_id
    assert log.before_value is None
    assert log.after_value == {
        "male_min": 40.0,
        "male_max": 60.0,
        "female_min": 45.0,
        "female_max": 65.0,
        "graph_male_min": 0.0,
        "graph_male_max": 80.0,
        "graph_female_min": 0.0,
        "graph_female_max": 85.0,
        "basic_graph_type": 2,
        "detail_graph_type": 3,
        "is_positive": None,
    }


async def test_replace_criteria_changed_value_keeps_old_row_inactive(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    await client.put(_criteria_url(small.id), json=_CRITERIA_REQUEST, headers=headers)

    response = await client.put(
        _criteria_url(small.id), json={**_CRITERIA_REQUEST, "maleMax": 70}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["data"]["maleMax"] == 70.0
    rows = await SmallCheckupCriteria.filter(small_checkup_id=small.id).order_by("id")
    assert [(row.is_active, row.male_max) for row in rows] == [(False, 60.0), (True, 70.0)]
    log = (
        await AuditLog.filter(action=AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED)
        .order_by("-id")
        .first()
    )
    assert log is not None
    assert (log.before_value, log.after_value) == ({"male_max": 60.0}, {"male_max": 70.0})


async def test_replace_criteria_same_values_adds_nothing(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    await client.put(_criteria_url(small.id), json=_CRITERIA_REQUEST, headers=headers)

    response = await client.put(_criteria_url(small.id), json=_CRITERIA_REQUEST, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == _CRITERIA_BODY
    assert await SmallCheckupCriteria.filter(small_checkup_id=small.id).count() == 1
    assert await AuditLog.filter(action=AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED).count() == 1


@pytest.mark.parametrize(
    ("body", "is_evaluation_use", "error_code"),
    [
        (_CRITERIA_REQUEST, True, "SMALL_CHECKUP_EVALUATION_LOCKED"),
        (
            {**_CRITERIA_REQUEST, "basicGraphType": 0},
            False,
            "SMALL_CHECKUP_CRITERIA_GRAPH_TYPE_INVALID",
        ),
        (
            {**_CRITERIA_REQUEST, "femaleMin": 70, "femaleMax": 40},
            False,
            "SMALL_CHECKUP_CRITERIA_RANGE_INVALID",
        ),
    ],
)
async def test_replace_criteria_rule_violation_returns_422(
    client: AsyncClient, body: dict[str, object], is_evaluation_use: bool, error_code: str
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(is_evaluation_use=is_evaluation_use)

    response = await client.put(_criteria_url(small.id), json=body, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == error_code
    assert not await SmallCheckupCriteria.filter(small_checkup_id=small.id).exists()
    assert not await AuditLog.filter(action=AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED).exists()


_FULL_CRITERIA_JSON = (
    '"maleMax": 60, "femaleMin": 45, "femaleMax": 65, "graphMaleMin": 0, "graphMaleMax": 80,'
    ' "graphFemaleMin": 0, "graphFemaleMax": 85, "basicGraphType": 2, "detailGraphType": 3,'
    ' "isPositive": null, "reason": "기준 조정"'
)


@pytest.mark.parametrize(
    "content",
    [
        # 칸이 빠짐
        '{"maleMin": 40}',
        # 모르는 칸 (사용 여부는 서버가 정한다)
        '{"maleMin": 40, ' + _FULL_CRITERIA_JSON + ', "isActive": false}',
        # DB 에 넣을 수 없는 수
        '{"maleMin": NaN, ' + _FULL_CRITERIA_JSON + "}",
    ],
)
async def test_replace_criteria_invalid_body_returns_400(client: AsyncClient, content: str) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()

    response = await client.put(
        _criteria_url(small.id),
        content=content,
        headers={**headers, "Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await SmallCheckupCriteria.filter(small_checkup_id=small.id).exists()


async def test_replace_criteria_reason_strips_spaces_and_keeps_255_chars(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    reason = "가" * 255

    response = await client.put(
        _criteria_url(small.id), json={**_CRITERIA_BODY, "reason": f"  {reason}  "}, headers=headers
    )

    assert response.status_code == 200
    saved = await SmallCheckupCriteria.get(small_checkup_id=small.id)
    assert saved.reason == reason


@pytest.mark.parametrize("reason", [None, "", "   ", "가" * 256])
async def test_replace_criteria_missing_or_bad_reason_returns_400(
    client: AsyncClient, reason: str | None
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    body = dict(_CRITERIA_BODY) if reason is None else {**_CRITERIA_BODY, "reason": reason}

    response = await client.put(_criteria_url(small.id), json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await SmallCheckupCriteria.filter(small_checkup_id=small.id).exists()


async def test_replace_criteria_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.put(_criteria_url(999999), json=_CRITERIA_REQUEST, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SMALL_CHECKUP_NOT_FOUND"


def _histories_url(small_checkup_id: int) -> str:
    return f"{_SMALL_URL}/{small_checkup_id}/criteria-histories"


async def test_list_criteria_histories_returns_all_rows_newest_first(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    imported = await create_small_checkup_criteria(small_checkup=small)
    await client.put(_criteria_url(small.id), json=_CRITERIA_REQUEST, headers=headers)
    await client.put(
        _criteria_url(small.id),
        json={**_CRITERIA_BODY, "maleMax": 70, "reason": "남성 기준 조정"},
        headers=headers,
    )

    response = await client.get(_histories_url(small.id), headers=headers)

    assert response.status_code == 200
    rows = await SmallCheckupCriteria.filter(small_checkup_id=small.id).order_by("-id")
    admin = await Account.get(id=rows[0].account_id)
    data = response.json()["data"]
    assert [item["id"] for item in data] == [row.id for row in rows]
    assert data[0] == {
        "id": rows[0].id,
        "changedAt": to_kst(rows[0].created_at).isoformat(timespec="seconds"),
        "accountName": admin.name,
        "reason": "남성 기준 조정",
        "isActive": True,
        **_CRITERIA_BODY,
        "maleMax": 70.0,
    }
    assert (data[1]["accountName"], data[1]["reason"], data[1]["isActive"]) == (
        admin.name,
        _CRITERIA_REASON,
        False,
    )
    # 마이그레이션으로 넣은 기준은 바꾼 관리자와 사유가 없다.
    assert (data[2]["id"], data[2]["accountName"], data[2]["reason"]) == (imported.id, None, None)


async def test_list_criteria_histories_evaluation_item_returns_rows(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup(is_evaluation_use=True)
    criteria = await create_small_checkup_criteria(small_checkup=small)

    response = await client.get(_histories_url(small.id), headers=headers)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["data"]] == [criteria.id]


async def test_list_criteria_histories_without_criteria_returns_empty(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()

    response = await client.get(_histories_url(small.id), headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_criteria_histories_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.get(_histories_url(999999), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SMALL_CHECKUP_NOT_FOUND"


async def test_list_criteria_histories_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    headers = await _login_headers(client, account_role=AccountRole.USER, center_id=center.id)
    small = await create_small_checkup()

    response = await client.get(_histories_url(small.id), headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"
