"""센터 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import pytest
from httpx import AsyncClient
from pytest_mock import MockerFixture

from app.audit_logs.service import AuditLogService
from app.db.models import AuditLog, CenterGroup, CheckupCenter
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from app.enums.checkup_centers import CenterAccessScope
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import (
    create_center_group,
    create_checkup_center,
    create_hospital_category,
)
from tests.logins import post_login

_CENTERS_URL = "/api/v1/checkup-centers"
_GROUPS_URL = "/api/v1/center-groups"


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    account = await create_account(account_role=AccountRole.ADMIN)
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def test_list_checkup_centers_returns_page(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원", code="HC2")
    center = await create_checkup_center(
        code="H00007",
        name_kor="KMI 강남",
        hospital_category=category,
        group=await create_center_group(group_name="KMI"),
    )
    await create_checkup_center(name_kor="부산센터")

    response = await client.get(
        _CENTERS_URL, params={"search": "강남", "category": "HC2"}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "items": [
            {
                "id": center.id,
                "name": "KMI 강남",
                "code": "H00007",
                "category": "종합병원",
                "tel": "0212345678",
                "address": "서울 강남구 테헤란로 123, 5층",
                "groupName": "KMI",
                "isOperation": True,
                "accessScope": "CENTER",
            }
        ],
        "pageData": {"page": 1, "pages": 1, "size": 20, "total": 1},
    }


async def test_list_checkup_centers_camel_case_query_filters_and_pages(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    group = await create_center_group(group_name="KMI")
    expected = await create_checkup_center(group=group, is_operation=False)
    await create_checkup_center(group=group, is_operation=True)
    await create_checkup_center(is_operation=False)

    response = await client.get(
        _CENTERS_URL,
        params={"isOperation": "false", "groupId": group.id, "page": 1, "size": 1},
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["id"] for item in data["items"]] == [expected.id]
    assert data["pageData"] == {"page": 1, "pages": 1, "size": 1, "total": 1}


@pytest.mark.parametrize("name", ["is_operation", "group_id", "unknown"])
async def test_list_checkup_centers_unknown_query_name_returns_400(
    client: AsyncClient, name: str
) -> None:
    headers = await _admin_headers(client)

    response = await client.get(_CENTERS_URL, params={name: "1"}, headers=headers)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["query", name]]


async def test_list_checkup_centers_unknown_category_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.get(_CENTERS_URL, params={"category": "HC99"}, headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HOSPITAL_CATEGORY_NOT_FOUND"


async def test_get_checkup_center_returns_detail(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남", is_operation=False)

    response = await client.get(f"{_CENTERS_URL}/{center.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": center.id,
        "name": "KMI 강남",
        "code": "H00007",
        "category": "종합병원",
        "tel": "0212345678",
        "address": "서울 강남구 테헤란로 123, 5층",
        "isGroup": False,
        "groupName": "",
        "isOperation": False,
        "accessScope": "CENTER",
    }


async def test_get_checkup_center_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/999999", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_NOT_FOUND"


async def test_get_checkup_center_non_number_id_returns_400_with_camel_case_location(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/abc", headers=headers)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["path", "centerId"]]


async def test_check_center_code_new_code_returns_200(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00001")

    response = await client.get(f"{_CENTERS_URL}/codes/H00002", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] is None


async def test_check_center_code_existing_code_returns_409(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00001")

    response = await client.get(f"{_CENTERS_URL}/codes/H00001", headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CENTER_CODE_DUPLICATED"


@pytest.mark.parametrize("code", ["12345", "h12345", "H", "H12a45", "H" + "1" * 30])
async def test_check_center_code_wrong_format_returns_400(client: AsyncClient, code: str) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/codes/{code}", headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_check_center_code_max_length_returns_200(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.get(f"{_CENTERS_URL}/codes/H{'1' * 29}", headers=headers)

    assert response.status_code == 200


async def test_list_center_groups_returns_all(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    first = await create_center_group(group_name="하나로")
    second = await create_center_group(group_name="KMI")

    response = await client.get(_GROUPS_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": first.id, "name": "하나로"},
        {"id": second.id, "name": "KMI"},
    ]


@pytest.mark.parametrize(
    "url",
    [_CENTERS_URL, f"{_CENTERS_URL}/1", f"{_CENTERS_URL}/codes/H00001", _GROUPS_URL],
)
async def test_center_apis_hospital_account_returns_403(client: AsyncClient, url: str) -> None:
    account = await create_account(
        account_role=AccountRole.USER, center_id=(await create_checkup_center()).id
    )
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    response = await client.get(url, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


@pytest.mark.parametrize(
    "url",
    [_CENTERS_URL, f"{_CENTERS_URL}/1", f"{_CENTERS_URL}/codes/H00001", _GROUPS_URL],
)
async def test_center_apis_no_token_returns_401(client: AsyncClient, url: str) -> None:
    response = await client.get(url)

    assert response.status_code == 401


def _create_body(**fields: object) -> dict[str, object]:
    body: dict[str, object] = {
        "name": "KMI 강남",
        "code": "H00012",
        "category": "종합병원",
        "tel": "02-1234-5678",
        "address": "서울 강남구 테헤란로 1",
        "isGroup": True,
        "groupName": "KMI",
        "accessScope": "CENTER",
    }
    return body | fields


async def test_create_checkup_center_new_group_returns_201_and_records_audit(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    body = _create_body(name="  KMI 강남 ", isOperation=False, accessScope="CENTER_GROUP")

    response = await client.post(
        _CENTERS_URL, json=body, headers=headers | {"X-Forwarded-For": "203.0.113.5"}
    )

    assert response.status_code == 201
    data = response.json()["data"]
    center = await CheckupCenter.get(id=data["id"])
    group = await CenterGroup.get(group_name="KMI")
    assert data == {
        "id": center.id,
        "name": "KMI 강남",
        "code": "H00012",
        "category": "종합병원",
        "tel": "02-1234-5678",
        "address": "서울 강남구 테헤란로 1",
        "isGroup": True,
        "groupName": "KMI",
        "isOperation": False,
        "accessScope": "CENTER_GROUP",
    }
    assert (center.hospital_category_id, center.group_id) == (category.id, group.id)
    logs = await AuditLog.filter(target_type__not=AuditTargetType.ACCOUNT).order_by("id")
    assert [(log.action, log.target_type, log.target_id) for log in logs] == [
        (AuditAction.CENTER_GROUP_CREATED, AuditTargetType.CENTER_GROUP, str(group.id)),
        (AuditAction.CENTER_CREATED, AuditTargetType.CHECKUP_CENTER, str(center.id)),
    ]
    assert logs[0].after_value == {"group_name": "KMI"}
    assert logs[1].before_value is None
    assert logs[1].after_value == {
        "code": "H00012",
        "name_kor": "KMI 강남",
        "hospital_category_id": category.id,
        "tel": "02-1234-5678",
        "address_full": "서울 강남구 테헤란로 1",
        "group_id": group.id,
        "is_operation": False,
        "access_scope": "CENTER_GROUP",
    }
    assert all(log.actor_type == AuditActorType.ADMIN for log in logs)
    assert all(log.ip_address == "203.0.113.5" for log in logs)


async def test_create_checkup_center_group_name_differs_in_case_uses_existing_group(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="종합병원")
    group = await create_center_group(group_name="KMI")

    response = await client.post(_CENTERS_URL, json=_create_body(groupName="kmi"), headers=headers)

    assert response.status_code == 201
    assert response.json()["data"]["groupName"] == "KMI"
    assert await CenterGroup.all().count() == 1
    center = await CheckupCenter.get(id=response.json()["data"]["id"])
    assert center.group_id == group.id
    logs = await AuditLog.filter(target_type__not=AuditTargetType.ACCOUNT)
    assert [log.action for log in logs] == [AuditAction.CENTER_CREATED]


async def test_create_checkup_center_no_group_ignores_group_name(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="종합병원")

    response = await client.post(
        _CENTERS_URL, json=_create_body(isGroup=False, groupName="KMI"), headers=headers
    )

    assert response.status_code == 201
    assert (response.json()["data"]["isGroup"], response.json()["data"]["groupName"]) == (
        False,
        "",
    )
    assert await CenterGroup.all().count() == 0


async def test_create_checkup_center_existing_code_returns_409_and_saves_nothing(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    await create_checkup_center(code="H00012", hospital_category=category)
    center_count = await CheckupCenter.all().count()

    response = await client.post(
        _CENTERS_URL, json=_create_body(groupName="새 그룹"), headers=headers
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CENTER_CODE_DUPLICATED"
    # 같은 요청에서 만든 병원대분류와 감사 기록도 함께 취소된다.
    assert await CheckupCenter.all().count() == center_count
    assert not await CenterGroup.filter(group_name="새 그룹").exists()
    assert not await AuditLog.filter(target_type__not=AuditTargetType.ACCOUNT).exists()


async def test_create_checkup_center_unknown_category_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.post(_CENTERS_URL, json=_create_body(), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HOSPITAL_CATEGORY_NOT_FOUND"


@pytest.mark.parametrize(
    "fields",
    [
        {"isGroup": True, "groupName": "  "},
        {"name": "   "},
        {"code": "X00012"},
        {"tel": "0" * 21},
        {"is_group": True},
        {"isGroup": False, "accessScope": "CENTER_GROUP"},
        {"accessScope": "GROUP"},
    ],
)
async def test_create_checkup_center_invalid_body_returns_400(
    client: AsyncClient, fields: dict[str, object]
) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="종합병원")

    response = await client.post(_CENTERS_URL, json=_create_body(**fields), headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_create_checkup_center_without_access_scope_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="종합병원")
    body = _create_body()
    del body["accessScope"]

    response = await client.post(_CENTERS_URL, json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_create_checkup_center_no_group_without_group_name_returns_201(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="종합병원")
    body = _create_body(isGroup=False)
    del body["groupName"]

    response = await client.post(_CENTERS_URL, json=body, headers=headers)

    assert response.status_code == 201
    assert (response.json()["data"]["isGroup"], response.json()["data"]["groupName"]) == (False, "")


def _update_body(**fields: object) -> dict[str, object]:
    """기본값은 create_checkup_center 로 만든 센터의 지금 값과 같다 (병원대분류 없음)."""
    body: dict[str, object] = {
        "name": "강남센터",
        "category": "종합병원",
        "tel": "0212345678",
        "address": "서울 강남구 테헤란로 123, 5층",
        "isGroup": False,
        "isOperation": True,
        "accessScope": "CENTER",
    }
    return body | fields


async def test_update_checkup_center_changed_fields_returns_detail_and_records_changes(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    center = await create_checkup_center(
        code="H00012", name_kor="KMI 강남", hospital_category=category
    )

    response = await client.put(
        f"{_CENTERS_URL}/{center.id}",
        json=_update_body(name="KMI 강남센터", isOperation=False),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "id": center.id,
        "name": "KMI 강남센터",
        "code": "H00012",
        "category": "종합병원",
        "tel": "0212345678",
        "address": "서울 강남구 테헤란로 123, 5층",
        "isGroup": False,
        "groupName": "",
        "isOperation": False,
        "accessScope": "CENTER",
    }
    saved = await CheckupCenter.get(id=center.id)
    assert (saved.name_kor, saved.is_operation) == ("KMI 강남센터", False)
    log = await AuditLog.get(action=AuditAction.CENTER_UPDATED)
    assert (log.target_type, log.target_id) == (AuditTargetType.CHECKUP_CENTER, str(center.id))
    # 나머지 칸은 지금 값과 같아 남지 않는다.
    assert log.before_value == {"name_kor": "KMI 강남", "is_operation": True}
    assert log.after_value == {"name_kor": "KMI 강남센터", "is_operation": False}


async def test_update_checkup_center_group_and_category_changes_ids(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="의원")
    center = await create_checkup_center(group=await create_center_group(group_name="KMI"))

    response = await client.put(
        f"{_CENTERS_URL}/{center.id}",
        json=_update_body(category="의원", isGroup=True, groupName="하나로"),
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["category"], data["isGroup"], data["groupName"]) == ("의원", True, "하나로")
    new_group = await CenterGroup.get(group_name="하나로")
    saved = await CheckupCenter.get(id=center.id)
    assert saved.group_id == new_group.id


async def test_update_checkup_center_group_off_without_group_name_clears_group(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    center = await create_checkup_center(
        group=await create_center_group(), hospital_category=category
    )

    response = await client.put(f"{_CENTERS_URL}/{center.id}", json=_update_body(), headers=headers)

    assert response.status_code == 200
    assert (response.json()["data"]["isGroup"], response.json()["data"]["groupName"]) == (False, "")
    saved = await CheckupCenter.get(id=center.id)
    assert saved.group_id is None


async def test_update_checkup_center_nothing_changed_saves_no_audit(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    center = await create_checkup_center(name_kor="KMI 강남", hospital_category=category)
    before = await CheckupCenter.get(id=center.id)

    response = await client.put(
        f"{_CENTERS_URL}/{center.id}", json=_update_body(name=" KMI 강남 "), headers=headers
    )

    assert response.status_code == 200
    assert not await AuditLog.filter(action=AuditAction.CENTER_UPDATED).exists()
    saved = await CheckupCenter.get(id=center.id)
    assert saved.updated_at == before.updated_at


async def test_update_checkup_center_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)
    await create_hospital_category(name="종합병원")

    response = await client.put(f"{_CENTERS_URL}/999999", json=_update_body(), headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_NOT_FOUND"


async def test_update_checkup_center_code_sent_returns_400_and_keeps_code(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00002")

    response = await client.put(
        f"{_CENTERS_URL}/{center.id}", json=_update_body(code="H00003"), headers=headers
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    saved = await CheckupCenter.get(id=center.id)
    assert saved.code == "H00002"


@pytest.mark.parametrize(
    "field", ["name", "category", "tel", "address", "isGroup", "isOperation", "accessScope"]
)
async def test_update_checkup_center_missing_field_returns_400(
    client: AsyncClient, field: str
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    body = _update_body()
    del body[field]

    response = await client.put(f"{_CENTERS_URL}/{center.id}", json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_update_checkup_center_access_scope_change_saves_and_records(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    center = await create_checkup_center(
        group=await create_center_group(group_name="KMI"), hospital_category=category
    )

    response = await client.put(
        f"{_CENTERS_URL}/{center.id}",
        json=_update_body(isGroup=True, groupName="KMI", accessScope="CENTER_GROUP"),
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["data"]["accessScope"] == "CENTER_GROUP"
    saved = await CheckupCenter.get(id=center.id)
    assert saved.access_scope == CenterAccessScope.CENTER_GROUP
    log = await AuditLog.get(action=AuditAction.CENTER_UPDATED)
    assert log.before_value == {"access_scope": "CENTER"}
    assert log.after_value == {"access_scope": "CENTER_GROUP"}


async def test_update_checkup_center_group_scope_without_group_returns_400(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()

    response = await client.put(
        f"{_CENTERS_URL}/{center.id}",
        json=_update_body(accessScope="CENTER_GROUP"),
        headers=headers,
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    saved = await CheckupCenter.get(id=center.id)
    assert saved.access_scope == CenterAccessScope.CENTER


@pytest.mark.parametrize("group_name", [None, "", "  "])
async def test_update_checkup_center_group_on_without_group_name_returns_400(
    client: AsyncClient, group_name: str | None
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    body = _update_body(isGroup=True)
    if group_name is not None:
        body["groupName"] = group_name

    response = await client.put(f"{_CENTERS_URL}/{center.id}", json=body, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("method", ["POST", "PUT"])
async def test_create_update_checkup_center_hospital_account_returns_403(
    client: AsyncClient, method: str
) -> None:
    center = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
    url = _CENTERS_URL if method == "POST" else f"{_CENTERS_URL}/{center.id}"

    response = await client.request(method, url, json=_create_body(), headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_delete_checkup_center_returns_204_and_records_values_before(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    group = await create_center_group(group_name="KMI")
    center = await create_checkup_center(
        code="H00012", name_kor="KMI 강남", hospital_category=category, group=group
    )

    response = await client.delete(f"{_CENTERS_URL}/{center.id}", headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    assert not await CheckupCenter.filter(id=center.id).exists()
    # 병원대분류는 지우지 않는다.
    assert await CenterGroup.filter(id=group.id).exists()
    log = await AuditLog.get(action=AuditAction.CENTER_DELETED)
    assert (log.target_type, log.target_id) == (AuditTargetType.CHECKUP_CENTER, str(center.id))
    assert log.before_value == {
        "code": "H00012",
        "name_kor": "KMI 강남",
        "hospital_category_id": category.id,
        "tel": "0212345678",
        "address_full": "서울 강남구 테헤란로 123, 5층",
        "group_id": group.id,
        "is_operation": True,
        "access_scope": "CENTER",
    }
    assert log.after_value is None
    assert log.actor_type == AuditActorType.ADMIN


async def test_delete_checkup_center_with_account_returns_409_and_keeps_all(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )

    response = await client.delete(f"{_CENTERS_URL}/{center.id}", headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CENTER_IN_USE"
    assert await CheckupCenter.filter(id=center.id).exists()
    assert not await AuditLog.filter(action=AuditAction.CENTER_DELETED).exists()


async def test_delete_checkup_center_audit_failure_keeps_center(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center()
    # 감사 기록이 실패하면 삭제도 취소된다 (같은 트랜잭션).
    mocker.patch.object(AuditLogService, "record", side_effect=RuntimeError("audit failed"))

    response = await client.delete(f"{_CENTERS_URL}/{center.id}", headers=headers)

    assert response.status_code == 500
    assert await CheckupCenter.filter(id=center.id).exists()


async def test_delete_checkup_center_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.delete(f"{_CENTERS_URL}/999999", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_NOT_FOUND"


async def test_delete_checkup_center_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    response = await client.delete(f"{_CENTERS_URL}/{center.id}", headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


_ACCESSIBLE_URL = f"{_CENTERS_URL}/accessible"


async def _hospital_headers(client: AsyncClient, center: CheckupCenter) -> dict[str, str]:
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def test_list_accessible_centers_admin_returns_all_centers_by_name(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    busan = await create_checkup_center(code="H00002", name_kor="부산센터", is_operation=False)
    gangnam = await create_checkup_center(code="H00001", name_kor="강남센터")

    response = await client.get(_ACCESSIBLE_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": gangnam.id, "code": "H00001", "name": "강남센터", "isOperation": True},
        {"id": busan.id, "code": "H00002", "name": "부산센터", "isOperation": False},
    ]


async def test_list_accessible_centers_scope_center_returns_own_center(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(code="H00001", name_kor="강남센터", group=group)
    await create_checkup_center(group=group)

    response = await client.get(_ACCESSIBLE_URL, headers=await _hospital_headers(client, own))

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": own.id, "code": "H00001", "name": "강남센터", "isOperation": True}
    ]


async def test_list_accessible_centers_scope_center_group_returns_operating_group_centers(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(
        code="H00002",
        name_kor="강남센터",
        group=group,
        access_scope=CenterAccessScope.CENTER_GROUP,
    )
    gasan = await create_checkup_center(code="H00001", name_kor="가산센터", group=group)
    await create_checkup_center(name_kor="닫은센터", group=group, is_operation=False)
    await create_checkup_center(name_kor="다른그룹센터")

    response = await client.get(_ACCESSIBLE_URL, headers=await _hospital_headers(client, own))

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"id": gasan.id, "code": "H00001", "name": "가산센터", "isOperation": True},
        {"id": own.id, "code": "H00002", "name": "강남센터", "isOperation": True},
    ]


async def test_list_accessible_centers_own_center_not_operating_returns_empty(
    client: AsyncClient,
) -> None:
    own = await create_checkup_center(is_operation=False)

    response = await client.get(_ACCESSIBLE_URL, headers=await _hospital_headers(client, own))

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_list_accessible_centers_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_ACCESSIBLE_URL)

    assert response.status_code == 401
