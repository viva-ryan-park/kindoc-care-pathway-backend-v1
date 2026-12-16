"""검사항목 관리 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient

from app.db.models import AuditLog, LargeCheckup, MiddleCheckup, SmallCheckup, SmallCheckupCriteria
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import (
    create_large_checkup,
    create_middle_checkup,
    create_small_checkup,
    create_small_checkup_criteria,
)

_LARGE_URL = "/api/v1/large-checkups"
_MIDDLE_URL = "/api/v1/middle-checkups"
_SMALL_URL = "/api/v1/small-checkups"


async def _login_headers(
    client: AsyncClient, *, account_role: AccountRole, center_id: int | None = None
) -> dict[str, str]:
    account = await create_account(account_role=account_role, center_id=center_id)
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def test_list_large_checkups_returns_tree_in_code_number_order(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    ca10 = await create_large_checkup(code="CA10", name="소변")
    ca2 = await create_large_checkup(code="CA2", name="혈액")
    ex12 = await create_middle_checkup(code="EX12", name="간", large_checkup=ca2)
    ex3 = await create_middle_checkup(code="EX3", name="지질", large_checkup=ca2)

    response = await client.get(_LARGE_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "id": ca2.id,
            "code": "CA2",
            "name": "혈액",
            "middleCheckups": [
                {"id": ex3.id, "code": "EX3", "name": "지질"},
                {"id": ex12.id, "code": "EX12", "name": "간"},
            ],
        },
        {"id": ca10.id, "code": "CA10", "name": "소변", "middleCheckups": []},
    ]


async def test_list_large_checkups_search_returns_matching_tree(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    liver = await create_large_checkup(code="CA2", name="간 기능")
    ast = await create_middle_checkup(code="EX1", name="효소", large_checkup=liver)
    blood = await create_large_checkup(code="CA10", name="혈액")
    lipid = await create_middle_checkup(code="EX3", name="간 지질", large_checkup=blood)
    await create_middle_checkup(code="EX4", name="빈혈", large_checkup=blood)
    await create_large_checkup(code="CA11", name="소변")

    response = await client.get(_LARGE_URL, params={"search": " 간 "}, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {
            "id": liver.id,
            "code": "CA2",
            "name": "간 기능",
            "middleCheckups": [{"id": ast.id, "code": "EX1", "name": "효소"}],
        },
        {
            "id": blood.id,
            "code": "CA10",
            "name": "혈액",
            "middleCheckups": [{"id": lipid.id, "code": "EX3", "name": "간 지질"}],
        },
    ]


async def test_list_large_checkups_search_no_match_returns_empty(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    await create_middle_checkup(code="EX1", name="효소")

    response = await client.get(_LARGE_URL, params={"search": "없는말"}, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_large_checkups_search_too_long_returns_400(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.get(_LARGE_URL, params={"search": "가" * 31}, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_large_checkups_hospital_account_returns_403(client: AsyncClient) -> None:
    headers = await _login_headers(
        client, account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )

    response = await client.get(_LARGE_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", _LARGE_URL),
        ("GET", _SMALL_URL),
        ("POST", _LARGE_URL),
        ("PATCH", f"{_LARGE_URL}/1"),
        ("POST", _MIDDLE_URL),
        ("PATCH", f"{_MIDDLE_URL}/1"),
        ("GET", f"{_SMALL_URL}/1"),
        ("POST", _SMALL_URL),
        ("PATCH", f"{_SMALL_URL}/1"),
        ("PUT", f"{_SMALL_URL}/1/criteria"),
    ],
)
async def test_checkup_item_apis_no_token_returns_401(
    client: AsyncClient, method: str, url: str
) -> None:
    response = await client.request(method, url, json={})

    assert response.status_code == 401


async def test_create_large_checkup_returns_201_and_records_audit(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.post(
        _LARGE_URL, json={"code": " CA36 ", "name": " 기타 검사 "}, headers=headers
    )

    assert response.status_code == 201
    saved = await LargeCheckup.get(code="CA36")
    assert response.json()["data"] == {"id": saved.id, "code": "CA36", "name": "기타 검사"}
    log = await AuditLog.get(action=AuditAction.LARGE_CHECKUP_CREATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.LARGE_CHECKUP, str(saved.id))
    assert log.actor_type == AuditActorType.ADMIN
    assert log.after_value == {"code": "CA36", "name": "기타 검사"}


async def test_create_large_checkup_existing_code_returns_409(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    await create_large_checkup(code="CA36")

    response = await client.post(
        _LARGE_URL, json={"code": "CA36", "name": "기타 검사"}, headers=headers
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "LARGE_CHECKUP_CODE_DUPLICATED"
    assert await LargeCheckup.filter(code="CA36").count() == 1
    assert not await AuditLog.filter(action=AuditAction.LARGE_CHECKUP_CREATED).exists()


@pytest.mark.parametrize(
    "body",
    [
        {"code": "CA036", "name": "기타"},
        {"code": "CA0", "name": "기타"},
        {"code": "CA", "name": "기타"},
        {"code": "ca36", "name": "기타"},
        {"code": "EX36", "name": "기타"},
        {"code": "CA100000000", "name": "기타"},
        {"code": "CA36", "name": "  "},
        {"code": "CA36", "name": "가" * 31},
        {"code": "CA36"},
    ],
)
async def test_create_large_checkup_invalid_body_returns_400(
    client: AsyncClient, body: dict[str, object]
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.post(_LARGE_URL, json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await LargeCheckup.exists()


async def test_create_large_checkup_eight_digit_code_returns_201(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.post(
        _LARGE_URL, json={"code": "CA10000000", "name": "기타"}, headers=headers
    )

    assert response.status_code == 201


async def test_update_large_checkup_returns_200_and_records_change(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup(code="CA3", name="혈액")

    response = await client.patch(
        f"{_LARGE_URL}/{large.id}", json={"name": "혈액 검사"}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["data"] == {"id": large.id, "code": "CA3", "name": "혈액 검사"}
    assert (await LargeCheckup.get(id=large.id)).name == "혈액 검사"
    log = await AuditLog.get(action=AuditAction.LARGE_CHECKUP_UPDATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.LARGE_CHECKUP, str(large.id))
    assert log.before_value == {"name": "혈액"}
    assert log.after_value == {"name": "혈액 검사"}


async def test_update_large_checkup_same_name_saves_no_audit(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup(code="CA3", name="혈액")

    response = await client.patch(
        f"{_LARGE_URL}/{large.id}", json={"name": "혈액"}, headers=headers
    )

    assert response.status_code == 200
    assert not await AuditLog.filter(action=AuditAction.LARGE_CHECKUP_UPDATED).exists()


async def test_update_large_checkup_code_field_returns_400(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup(code="CA3", name="혈액")

    response = await client.patch(f"{_LARGE_URL}/{large.id}", json={"code": "CA4"}, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (await LargeCheckup.get(id=large.id)).code == "CA3"


async def test_update_large_checkup_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.patch(f"{_LARGE_URL}/999999", json={"name": "혈액"}, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "LARGE_CHECKUP_NOT_FOUND"


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", _SMALL_URL),
        ("POST", _LARGE_URL),
        ("PATCH", f"{_LARGE_URL}/1"),
        ("POST", _MIDDLE_URL),
        ("PATCH", f"{_MIDDLE_URL}/1"),
        ("GET", f"{_SMALL_URL}/1"),
        ("POST", _SMALL_URL),
        ("PATCH", f"{_SMALL_URL}/1"),
        ("PUT", f"{_SMALL_URL}/1/criteria"),
    ],
)
async def test_change_checkup_category_hospital_account_returns_403(
    client: AsyncClient, method: str, url: str
) -> None:
    headers = await _login_headers(
        client, account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )

    response = await client.request(method, url, json={"name": "기타"}, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_create_middle_checkup_returns_201_and_records_audit(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup()

    response = await client.post(
        _MIDDLE_URL,
        json={"code": " EX159 ", "name": " 기타 ", "largeCheckupId": large.id},
        headers=headers,
    )

    assert response.status_code == 201
    saved = await MiddleCheckup.get(code="EX159")
    assert response.json()["data"] == {
        "id": saved.id,
        "code": "EX159",
        "name": "기타",
        "largeCheckupId": large.id,
    }
    log = await AuditLog.get(action=AuditAction.MIDDLE_CHECKUP_CREATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.MIDDLE_CHECKUP, str(saved.id))
    assert log.after_value == {"code": "EX159", "name": "기타", "large_checkup_id": large.id}


async def test_create_middle_checkup_existing_code_returns_409(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    middle = await create_middle_checkup(code="EX159")

    response = await client.post(
        _MIDDLE_URL,
        json={"code": "EX159", "name": "기타", "largeCheckupId": middle.large_checkup_id},
        headers=headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "MIDDLE_CHECKUP_CODE_DUPLICATED"
    assert not await AuditLog.filter(action=AuditAction.MIDDLE_CHECKUP_CREATED).exists()


async def test_create_middle_checkup_unknown_large_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.post(
        _MIDDLE_URL,
        json={"code": "EX159", "name": "기타", "largeCheckupId": 999999},
        headers=headers,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "LARGE_CHECKUP_NOT_FOUND"
    assert not await MiddleCheckup.exists()


@pytest.mark.parametrize(
    "body",
    [
        {"code": "EX0159", "name": "기타"},
        {"code": "EX0", "name": "기타"},
        {"code": "CA159", "name": "기타"},
        {"code": "EX100000000", "name": "기타"},
        {"code": "EX159", "name": "  "},
        {"code": "EX159", "name": "가" * 31},
        {"code": "EX159"},
    ],
)
async def test_create_middle_checkup_invalid_body_returns_400(
    client: AsyncClient, body: dict[str, object]
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    large = await create_large_checkup()

    response = await client.post(
        _MIDDLE_URL, json=body | {"largeCheckupId": large.id}, headers=headers
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await MiddleCheckup.exists()


async def test_update_middle_checkup_move_large_moves_small_checkups(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    middle = await create_middle_checkup(code="EX7", name="지질")
    small = await create_small_checkup(middle_checkup=middle)
    evaluation_small = await create_small_checkup(middle_checkup=middle, is_evaluation_use=True)
    new_large = await create_large_checkup()

    response = await client.patch(
        f"{_MIDDLE_URL}/{middle.id}",
        json={"name": "지질 검사", "largeCheckupId": new_large.id},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": middle.id,
        "code": "EX7",
        "name": "지질 검사",
        "largeCheckupId": new_large.id,
    }
    for item in [small, evaluation_small]:
        assert (await SmallCheckup.get(id=item.id)).large_checkup_id == new_large.id
    log = await AuditLog.get(action=AuditAction.MIDDLE_CHECKUP_UPDATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.MIDDLE_CHECKUP, str(middle.id))
    assert log.before_value == {"name": "지질", "large_checkup_id": middle.large_checkup_id}
    assert log.after_value == {"name": "지질 검사", "large_checkup_id": new_large.id}


async def test_update_middle_checkup_unknown_large_keeps_everything(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    middle = await create_middle_checkup(name="지질")

    response = await client.patch(
        f"{_MIDDLE_URL}/{middle.id}",
        json={"name": "지질 검사", "largeCheckupId": 999999},
        headers=headers,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "LARGE_CHECKUP_NOT_FOUND"
    saved = await MiddleCheckup.get(id=middle.id)
    assert (saved.name, saved.large_checkup_id) == ("지질", middle.large_checkup_id)


async def test_update_middle_checkup_code_field_returns_400(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    middle = await create_middle_checkup(code="EX7")

    response = await client.patch(
        f"{_MIDDLE_URL}/{middle.id}", json={"code": "EX8"}, headers=headers
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_update_middle_checkup_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.patch(f"{_MIDDLE_URL}/999999", json={"name": "지질"}, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "MIDDLE_CHECKUP_NOT_FOUND"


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


def _criteria_url(small_checkup_id: int) -> str:
    return f"{_SMALL_URL}/{small_checkup_id}/criteria"


async def test_get_small_checkup_with_criteria_returns_active_criteria(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()
    await create_small_checkup_criteria(small_checkup=small, is_active=False)
    await client.put(_criteria_url(small.id), json=_CRITERIA_BODY, headers=headers)

    response = await client.get(f"{_SMALL_URL}/{small.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"]["criteria"] == _CRITERIA_BODY


async def test_replace_criteria_first_time_returns_200_and_records_audit(
    client: AsyncClient,
) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)
    small = await create_small_checkup()

    response = await client.put(_criteria_url(small.id), json=_CRITERIA_BODY, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == _CRITERIA_BODY
    saved = await SmallCheckupCriteria.get(small_checkup_id=small.id)
    assert (saved.is_active, saved.male_max, saved.detail_graph_type) == (True, 60.0, 3)
    log = await AuditLog.get(action=AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED)
    assert (log.actor_type, log.target_type, log.target_id) == (
        AuditActorType.ADMIN,
        AuditTargetType.SMALL_CHECKUP,
        str(small.id),
    )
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
    await client.put(_criteria_url(small.id), json=_CRITERIA_BODY, headers=headers)

    response = await client.put(
        _criteria_url(small.id), json={**_CRITERIA_BODY, "maleMax": 70}, headers=headers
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
    await client.put(_criteria_url(small.id), json=_CRITERIA_BODY, headers=headers)

    response = await client.put(_criteria_url(small.id), json=_CRITERIA_BODY, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == _CRITERIA_BODY
    assert await SmallCheckupCriteria.filter(small_checkup_id=small.id).count() == 1
    assert await AuditLog.filter(action=AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED).count() == 1


@pytest.mark.parametrize(
    ("body", "is_evaluation_use", "error_code"),
    [
        (_CRITERIA_BODY, True, "SMALL_CHECKUP_EVALUATION_LOCKED"),
        (
            {**_CRITERIA_BODY, "basicGraphType": 0},
            False,
            "SMALL_CHECKUP_CRITERIA_GRAPH_TYPE_INVALID",
        ),
        (
            {**_CRITERIA_BODY, "femaleMin": 70, "femaleMax": 40},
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
    ' "isPositive": null'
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


async def test_replace_criteria_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _login_headers(client, account_role=AccountRole.ADMIN)

    response = await client.put(_criteria_url(999999), json=_CRITERIA_BODY, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SMALL_CHECKUP_NOT_FOUND"
