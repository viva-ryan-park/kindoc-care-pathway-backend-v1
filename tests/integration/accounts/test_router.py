"""계정 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.db.models import Account, AuditLog, LoginFailure, LoginLock, PasswordHistory
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction
from app.enums.login_locks import LoginLockScope
from app.lib.passwords import verify_password
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.login_locks import create_login_failures, create_login_lock
from tests.logins import post_login

_ME_URL = "/api/v1/accounts/me"
_ACCOUNTS_URL = "/api/v1/accounts"


async def _login(client: AsyncClient, email: str) -> str:
    response = await post_login(client, json={"email": email, "password": PASSWORD})
    access_token: str = response.json()["data"]["accessToken"]
    return access_token


def _bearer(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def test_get_my_account_valid_token_returns_my_account(client: AsyncClient) -> None:
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    account = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    await create_account(email="lee@kindoc.care")
    access_token = await _login(client, "kim@kindoc.care")
    before = datetime.now(UTC).replace(microsecond=0)

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    data = response.json()["data"]
    last_visit_at = data.pop("lastVisitAt")
    assert data == {
        "id": account.id,
        "userKey": account.user_key,
        "email": "kim@kindoc.care",
        "name": "홍길동",
        "accountRole": "USER",
        "accessService": "PATHWAY",
        "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
        "isActive": True,
        "isAccountManager": False,
        "isPasswordChangeRequired": False,
        "isTotpRegistered": False,
        "isTotpSetupRequired": False,
    }
    # 이 요청의 접속 기록이 먼저 저장되므로 지금 시각이 나온다. 응답은 KST 다.
    assert last_visit_at.endswith("+09:00")
    assert datetime.fromisoformat(last_visit_at) >= before
    saved = await Account.get(id=account.id)
    assert saved.last_visit_at is not None
    assert datetime.fromisoformat(last_visit_at) == saved.last_visit_at.replace(microsecond=0)


async def test_get_my_account_admin_returns_null_center(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care", account_role=AccountRole.ADMIN)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["data"]["center"] is None


async def test_get_my_account_account_manager_returns_account_manager(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=True)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    assert response.json()["data"]["isAccountManager"] is True


async def test_get_my_account_no_token_returns_401_unauthenticated(
    client: AsyncClient,
) -> None:
    response = await client.get(_ME_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_get_my_account_after_logout_returns_401_unauthenticated(
    client: AsyncClient,
) -> None:
    await create_account(email="kim@kindoc.care")
    access_token = await _login(client, "kim@kindoc.care")
    await client.post("/api/v1/auth/logout", headers=_bearer(access_token))

    response = await client.get(_ME_URL, headers=_bearer(access_token))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_list_accounts_admin_returns_page(client: AsyncClient) -> None:
    admin = await create_account(email="admin@kindoc.care", is_account_manager=True)
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    user = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, headers=_bearer(access_token))

    assert response.status_code == 200
    data = response.json()["data"]
    # 관리자는 이 요청으로 로그인했으므로 마지막 접속 시각이 있다.
    admin_last_visit_at = data["items"][0].pop("lastVisitAt")
    assert admin_last_visit_at.endswith("+09:00")
    assert data == {
        "items": [
            {
                "id": admin.id,
                "userKey": admin.user_key,
                "accountRole": "ADMIN",
                "accessService": "PATHWAY",
                "center": None,
                "name": "홍길동",
                "email": "admin@kindoc.care",
                "isActive": True,
                "isAccountManager": True,
                "isLocked": False,
                "isInactive": False,
                "isTotpRegistered": True,
            },
            {
                "id": user.id,
                "userKey": user.user_key,
                "accountRole": "USER",
                "accessService": "PATHWAY",
                "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
                "name": "홍길동",
                "email": "kim@kindoc.care",
                "lastVisitAt": None,
                "isActive": True,
                "isAccountManager": False,
                "isLocked": False,
                "isInactive": False,
                "isTotpRegistered": False,
            },
        ],
        "pageData": {"page": 1, "pages": 1, "size": 50, "total": 2},
    }


async def test_list_accounts_camel_case_query_filters_and_pages(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care")
    gangnam = await create_checkup_center(name_kor="KMI 강남")
    busan = await create_checkup_center(name_kor="부산센터")
    target = await create_account(account_role=AccountRole.USER, center_id=gangnam.id)
    await create_account(account_role=AccountRole.USER, center_id=gangnam.id, is_active=False)
    await create_account(account_role=AccountRole.USER, center_id=busan.id)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(
        _ACCOUNTS_URL,
        params={
            "search": "강남",
            "centerId": gangnam.id,
            "accountRole": "USER",
            "accessService": "PATHWAY",
            "isActive": "true",
            "page": 1,
            "size": 10,
        },
        headers=_bearer(access_token),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["id"] for item in data["items"]] == [target.id]
    assert data["pageData"] == {"page": 1, "pages": 1, "size": 10, "total": 1}


@pytest.mark.parametrize(
    ("params", "location"),
    [
        ({"center_id": "1"}, ["query", "center_id"]),
        ({"accountRole": "MANAGER"}, ["query", "accountRole"]),
        ({"accessService": "CMS"}, ["query", "accessService"]),
        ({"isAccountManager": "maybe"}, ["query", "isAccountManager"]),
        ({"isLoginBlocked": "maybe"}, ["query", "isLoginBlocked"]),
        ({"is_login_blocked": "true"}, ["query", "is_login_blocked"]),
        ({"size": "101"}, ["query", "size"]),
    ],
)
async def test_list_accounts_invalid_query_returns_400(
    client: AsyncClient, params: dict[str, str], location: list[str]
) -> None:
    await create_account(email="admin@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, params=params, headers=_bearer(access_token))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [location]


async def test_list_accounts_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "kim@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_list_accounts_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_ACCOUNTS_URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_get_account_admin_returns_detail(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=True)
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")
    user = await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=center.id,
        is_password_change_required=True,
    )
    await Account.filter(id=user.id).update(phone_number="010-1234-5678")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/{user.id}", headers=_bearer(access_token))

    assert response.status_code == 200
    data = response.json()["data"]
    created_at = data.pop("createdAt")
    updated_at = data.pop("updatedAt")
    assert data == {
        "id": user.id,
        "userKey": user.user_key,
        "accountRole": "USER",
        "accessService": "PATHWAY",
        "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
        "name": "홍길동",
        "email": "kim@kindoc.care",
        "phoneNumber": "010-1234-5678",
        "isActive": True,
        "isAccountManager": False,
        "isPasswordChangeRequired": True,
        "isLocked": False,
        "isInactive": False,
        "isTotpRegistered": False,
        "lastVisitAt": None,
        "lastVisitIpAddress": None,
        "lastVisitUserAgent": None,
    }
    # 응답 시각은 KST 다.
    saved = await Account.get(id=user.id)
    assert created_at.endswith("+09:00")
    assert datetime.fromisoformat(created_at) == saved.created_at.replace(microsecond=0)
    assert datetime.fromisoformat(updated_at) == saved.updated_at.replace(microsecond=0)


async def test_get_account_admin_after_login_returns_last_visit(client: AsyncClient) -> None:
    admin = await create_account(email="admin@kindoc.care", is_account_manager=True)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(
        f"{_ACCOUNTS_URL}/{admin.id}",
        headers=_bearer(access_token)
        | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["lastVisitAt"] is not None
    assert (data["lastVisitIpAddress"], data["lastVisitUserAgent"]) == ("198.51.100.9", "Chrome/1")


async def test_get_account_unknown_id_returns_404(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=True)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/999999", headers=_bearer(access_token))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_get_account_non_number_id_returns_400_with_camel_case_location(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=True)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/abc", headers=_bearer(access_token))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [item["location"] for item in error["details"]] == [["path", "accountId"]]


async def test_get_account_without_manager_permission_returns_403(client: AsyncClient) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=False)
    target = await create_account(email="kim@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/{target.id}", headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_MANAGER_REQUIRED"


async def test_get_account_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    user = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "kim@kindoc.care")

    response = await client.get(f"{_ACCOUNTS_URL}/{user.id}", headers=_bearer(access_token))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_get_account_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(f"{_ACCOUNTS_URL}/1")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


_NEW_PASSWORD = "NewPassword1!"  # pragma: allowlist secret (테스트 전용 값)


async def _manager_headers(client: AsyncClient) -> dict[str, str]:
    await create_account(email="admin@kindoc.care", is_account_manager=True)
    return _bearer(await _login(client, "admin@kindoc.care"))


def _create_body(**fields: object) -> dict[str, object]:
    return {
        "email": "kim@kindoc.care",
        "password": _NEW_PASSWORD,
        "name": "김담당",
        "accountRole": "ADMIN",
        **fields,
    }


async def test_create_account_manager_returns_201_with_detail(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")

    response = await client.post(
        _ACCOUNTS_URL,
        headers=headers,
        json=_create_body(accountRole="USER", centerCode=center.code, phoneNumber="010-1234-5678"),
    )

    assert response.status_code == 201
    data = response.json()["data"]
    saved = await Account.get(email="kim@kindoc.care")
    for key in ("createdAt", "updatedAt"):
        assert data.pop(key).endswith("+09:00")
    assert data == {
        "id": saved.id,
        "userKey": saved.user_key,
        "accountRole": "USER",
        "accessService": "PATHWAY",
        "center": {"id": center.id, "name": "KMI 강남", "code": "H00007"},
        "name": "김담당",
        "email": "kim@kindoc.care",
        "phoneNumber": "010-1234-5678",
        "isActive": True,
        "isAccountManager": False,
        "isPasswordChangeRequired": True,
        "isLocked": False,
        "isInactive": False,
        "isTotpRegistered": False,
        "lastVisitAt": None,
        "lastVisitIpAddress": None,
        "lastVisitUserAgent": None,
    }


async def test_create_account_manager_saves_requested_values_and_hashed_password(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)

    response = await client.post(
        _ACCOUNTS_URL,
        headers=headers,
        json=_create_body(isAccountManager=True, isActive=False),
    )

    assert response.status_code == 201
    saved = await Account.get(email="kim@kindoc.care")
    assert (saved.is_account_manager, saved.is_active) == (True, False)
    assert saved.password_hash != _NEW_PASSWORD


async def test_create_account_manager_records_account_created(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")

    response = await client.post(
        _ACCOUNTS_URL,
        headers=headers | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
        json=_create_body(),
    )

    assert response.status_code == 201
    [log] = await AuditLog.filter(action=AuditAction.ACCOUNT_CREATED)
    assert log.actor_account_id == manager.id
    assert log.target_id == str(response.json()["data"]["id"])
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")
    assert log.after_value == {
        "email": "kim@kindoc.care",
        "name": "김담당",
        "phone_number": "",
        "account_role": "ADMIN",
        "access_service": "PATHWAY",
        "center_id": None,
        "is_account_manager": False,
        "is_active": True,
        "is_password_change_required": True,
    }


async def test_create_account_without_manager_permission_returns_403(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=False)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.post(_ACCOUNTS_URL, headers=_bearer(access_token), json=_create_body())

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_MANAGER_REQUIRED"
    assert not await Account.exists(email="kim@kindoc.care")


async def test_create_account_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await create_account(
        email="lee@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "lee@kindoc.care")

    response = await client.post(_ACCOUNTS_URL, headers=_bearer(access_token), json=_create_body())

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_create_account_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(_ACCOUNTS_URL, json=_create_body())

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_create_account_unknown_center_code_returns_404(client: AsyncClient) -> None:
    headers = await _manager_headers(client)

    response = await client.post(
        _ACCOUNTS_URL, headers=headers, json=_create_body(accountRole="USER", centerCode="H999999")
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_CODE_NOT_FOUND"
    assert not await Account.exists(email="kim@kindoc.care")


async def test_create_account_lowercase_center_code_saves_that_center(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    center = await create_checkup_center(code="H00007")

    response = await client.post(
        _ACCOUNTS_URL, headers=headers, json=_create_body(accountRole="USER", centerCode=" h00007 ")
    )

    assert response.status_code == 201
    assert response.json()["data"]["center"]["id"] == center.id
    assert (await Account.get(email="kim@kindoc.care")).center_id == center.id


async def test_create_account_not_operating_center_returns_422(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    center = await create_checkup_center(is_operation=False)

    response = await client.post(
        _ACCOUNTS_URL,
        headers=headers,
        json=_create_body(accountRole="USER", centerCode=center.code),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CENTER_NOT_OPERATING"
    assert not await Account.exists(email="kim@kindoc.care")


async def test_create_account_duplicated_email_returns_409(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    await create_account(email="kim@kindoc.care")

    response = await client.post(_ACCOUNTS_URL, headers=headers, json=_create_body())

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ACCOUNT_EMAIL_DUPLICATED"


@pytest.mark.parametrize(
    "fields",
    [
        {"accountRole": "USER"},
        {"accountRole": "ADMIN", "centerCode": "H1"},
        {"accountRole": "USER", "centerCode": "H1", "isAccountManager": True},
        {"accountRole": "USER", "centerCode": ""},
        {"accountRole": "USER", "centerId": 1},
        {"password": "short"},  # pragma: allowlist secret (테스트 전용 값)
        {"accessService": "PATHWAY"},
        {"is_active": True},
    ],
)
async def test_create_account_invalid_body_returns_400(
    client: AsyncClient, fields: dict[str, object]
) -> None:
    headers = await _manager_headers(client)

    response = await client.post(_ACCOUNTS_URL, headers=headers, json=_create_body(**fields))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not await Account.exists(email="kim@kindoc.care")


def _update_body(**fields: object) -> dict[str, object]:
    return {
        "name": "김담당",
        "phoneNumber": "",
        "accountRole": "ADMIN",
        "centerCode": None,
        "isAccountManager": False,
        "isActive": True,
        **fields,
    }


async def test_update_account_manager_returns_200_with_detail(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    center = await create_checkup_center(code="H00007", name_kor="KMI 강남")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}",
        headers=headers,
        json=_update_body(
            name="김새이름", phoneNumber="010-1", accountRole="USER", centerCode=center.code
        ),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["id"], data["name"], data["phoneNumber"]) == (target.id, "김새이름", "010-1")
    assert data["accountRole"] == "USER"
    assert data["center"] == {"id": center.id, "name": "KMI 강남", "code": "H00007"}
    saved = await Account.get(id=target.id)
    assert (saved.name, saved.account_role, saved.center_id) == (
        "김새이름",
        AccountRole.USER,
        center.id,
    )
    assert saved.email == "kim@kindoc.care"


async def test_update_account_manager_records_changed_fields(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")
    target = await create_account(email="kim@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}",
        headers=headers | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
        json=_update_body(isAccountManager=True),
    )

    assert response.status_code == 200
    [log] = await AuditLog.filter(action=AuditAction.ACCOUNT_UPDATED)
    assert (log.actor_account_id, log.target_id) == (manager.id, str(target.id))
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")
    assert (log.before_value, log.after_value) == (
        {"name": "홍길동", "is_account_manager": False},
        {"name": "김담당", "is_account_manager": True},
    )


async def test_update_account_turn_off_active_ends_that_login(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    await create_account(email="kim@kindoc.care")
    target_token = await _login(client, "kim@kindoc.care")
    target = await Account.get(email="kim@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}", headers=headers, json=_update_body(isActive=False)
    )

    assert response.status_code == 200
    saved = await Account.get(id=target.id)
    assert (saved.is_active, saved.refresh_token_hash) == (False, "")
    me = await client.get(_ME_URL, headers=_bearer(target_token))
    assert me.status_code == 401


async def test_update_account_own_role_returns_422(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{manager.id}",
        headers=headers,
        json=_update_body(isAccountManager=False, name="홍길동"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OWN_ACCOUNT_CHANGE_NOT_ALLOWED"
    assert (await Account.get(id=manager.id)).is_account_manager is True


async def test_update_account_own_name_returns_200(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{manager.id}",
        headers=headers,
        json=_update_body(name="홍새이름", isAccountManager=True),
    )

    assert response.status_code == 200
    assert (await Account.get(id=manager.id)).name == "홍새이름"


async def test_update_account_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _manager_headers(client)

    response = await client.put(f"{_ACCOUNTS_URL}/999999", headers=headers, json=_update_body())

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_update_account_not_operating_new_center_returns_422(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    center = await create_checkup_center(is_operation=False)

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}",
        headers=headers,
        json=_update_body(accountRole="USER", centerCode=center.code),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CENTER_NOT_OPERATING"
    assert (await Account.get(id=target.id)).account_role == AccountRole.ADMIN


async def test_update_account_unknown_center_code_returns_404(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}",
        headers=headers,
        json=_update_body(accountRole="USER", centerCode="H999999"),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CENTER_CODE_NOT_FOUND"
    assert (await Account.get(id=target.id)).account_role == AccountRole.ADMIN


async def test_update_account_without_manager_permission_returns_403(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=False)
    target = await create_account(email="kim@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}", headers=_bearer(access_token), json=_update_body()
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_MANAGER_REQUIRED"


@pytest.mark.parametrize(
    "fields",
    [
        {"email": "new@kindoc.care"},
        {"password": _NEW_PASSWORD},
        {"accountRole": "USER"},
        {"centerCode": "H1"},
        {"centerId": 1},
        {"is_active": True},
    ],
)
async def test_update_account_invalid_body_returns_400(
    client: AsyncClient, fields: dict[str, object]
) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}", headers=headers, json=_update_body(**fields)
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_update_account_missing_field_returns_400(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    body = _update_body()
    del body["isActive"]

    response = await client.put(f"{_ACCOUNTS_URL}/{target.id}", headers=headers, json=body)

    assert response.status_code == 400
    assert [item["location"] for item in response.json()["error"]["details"]] == [
        ["body", "isActive"]
    ]


async def test_update_account_status_manager_turns_off_and_ends_login(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care", refresh_token_hash="a" * 64)

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}/status", headers=headers, json={"isActive": False}
    )

    assert response.status_code == 200
    assert response.json()["data"]["isActive"] is False
    saved = await Account.get(id=target.id)
    assert (saved.is_active, saved.refresh_token_hash) == (False, "")
    [log] = await AuditLog.filter(action=AuditAction.ACCOUNT_UPDATED)
    assert (log.before_value, log.after_value) == ({"is_active": True}, {"is_active": False})


async def test_update_account_status_own_account_returns_422(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{manager.id}/status", headers=headers, json={"isActive": False}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OWN_ACCOUNT_CHANGE_NOT_ALLOWED"


async def test_update_account_status_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    user = await create_account(
        email="lee@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    access_token = await _login(client, "lee@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{user.id}/status",
        headers=_bearer(access_token),
        json={"isActive": False},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


async def test_update_account_status_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.put(f"{_ACCOUNTS_URL}/1/status", json={"isActive": False})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


_RESET_PASSWORD = "Reset1!pass"  # pragma: allowlist secret (테스트 전용 값)


async def test_reset_account_password_manager_returns_200_and_requires_change(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    await create_account(email="kim@kindoc.care")
    target_token = await _login(client, "kim@kindoc.care")
    target = await Account.get(email="kim@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}/password",
        headers=headers | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
        json={"password": _RESET_PASSWORD},
    )

    assert response.status_code == 200
    assert response.json()["data"]["isPasswordChangeRequired"] is True
    saved = await Account.get(id=target.id)
    assert verify_password(_RESET_PASSWORD, saved.password_hash)
    assert saved.refresh_token_hash == ""
    # 초기화 전 비밀번호는 이력에 남는다.
    [history] = await PasswordHistory.filter(account_id=target.id)
    assert history.password_hash == target.password_hash
    [log] = await AuditLog.filter(action=AuditAction.CREDENTIAL_RESET)
    assert log.target_id == str(target.id)
    assert (log.before_value, log.after_value) == (None, None)
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")
    # 그 계정의 로그인은 끝났다.
    me = await client.get(_ME_URL, headers=_bearer(target_token))
    assert me.status_code == 401


async def test_reset_account_password_then_change_back_to_previous_is_rejected(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    await client.put(
        f"{_ACCOUNTS_URL}/{target.id}/password", headers=headers, json={"password": _RESET_PASSWORD}
    )
    login = await post_login(client, json={"email": "kim@kindoc.care", "password": _RESET_PASSWORD})
    target_token = login.json()["data"]["accessToken"]

    response = await client.post(
        "/api/v1/auth/password",
        headers=_bearer(target_token),
        json={"currentPassword": _RESET_PASSWORD, "newPassword": PASSWORD},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PASSWORD_REUSED"


async def test_reset_account_password_own_account_returns_422(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{manager.id}/password",
        headers=headers,
        json={"password": _RESET_PASSWORD},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OWN_ACCOUNT_CHANGE_NOT_ALLOWED"
    assert (await Account.get(id=manager.id)).password_hash == manager.password_hash


async def test_reset_account_password_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _manager_headers(client)

    response = await client.put(
        f"{_ACCOUNTS_URL}/999999/password", headers=headers, json={"password": _RESET_PASSWORD}
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_reset_account_password_breaking_rule_returns_400(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}/password",
        headers=headers,
        json={"password": "short"},  # pragma: allowlist secret (테스트 전용 값)
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_reset_account_password_without_manager_permission_returns_403(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=False)
    target = await create_account(email="kim@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.put(
        f"{_ACCOUNTS_URL}/{target.id}/password",
        headers=_bearer(access_token),
        json={"password": _RESET_PASSWORD},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_MANAGER_REQUIRED"


async def test_list_accounts_locked_and_long_unvisited_marks_flags(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    await create_account(email="Kim@kindoc.care")
    old = await create_account(email="lee@kindoc.care")
    await Account.filter(id=old.id).update(
        created_at=datetime.now(UTC) - timedelta(days=91), last_visit_at=None
    )
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES, email="kim@kindoc.care")

    response = await client.get(_ACCOUNTS_URL, headers=headers)

    flags = {
        item["email"]: (item["isLocked"], item["isInactive"])
        for item in response.json()["data"]["items"]
    }
    assert flags == {
        "admin@kindoc.care": (False, False),
        "Kim@kindoc.care": (True, False),
        "lee@kindoc.care": (False, True),
    }


async def test_list_accounts_active_time_locks_marked_locked(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    for email in ("kim@kindoc.care", "lee@kindoc.care", "park@kindoc.care"):
        await create_account(email=email)
    now = datetime.now(UTC)
    later = now + timedelta(minutes=30)
    await create_login_lock(scope=LoginLockScope.EMAIL, locked_until=later, email="kim@kindoc.care")
    await create_login_lock(
        scope=LoginLockScope.EMAIL_AND_IP,
        locked_until=later,
        email="lee@kindoc.care",
        ip_address="203.0.113.7",
    )
    await create_login_lock(
        scope=LoginLockScope.EMAIL,
        locked_until=now - timedelta(minutes=1),
        email="park@kindoc.care",
    )

    response = await client.get(_ACCOUNTS_URL, headers=headers)
    blocked = await client.get(_ACCOUNTS_URL, params={"isLoginBlocked": "true"}, headers=headers)

    flags = {item["email"]: item["isLocked"] for item in response.json()["data"]["items"]}
    assert flags == {
        "admin@kindoc.care": False,
        "kim@kindoc.care": True,
        "lee@kindoc.care": True,
        "park@kindoc.care": False,
    }
    assert sorted(item["email"] for item in blocked.json()["data"]["items"]) == [
        "kim@kindoc.care",
        "lee@kindoc.care",
    ]


async def test_get_account_active_time_lock_marked_locked(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    await create_login_lock(
        scope=LoginLockScope.EMAIL,
        locked_until=datetime.now(UTC) + timedelta(minutes=30),
        email="kim@kindoc.care",
    )

    response = await client.get(f"{_ACCOUNTS_URL}/{target.id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["data"]["isLocked"] is True


async def test_unlock_account_manager_returns_204_and_login_succeeds(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    await Account.filter(id=target.id).update(
        created_at=datetime.now(UTC) - timedelta(days=91), last_visit_at=None
    )
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)
    await create_login_lock(locked_until=datetime.now(UTC) + timedelta(minutes=30))
    await create_login_failures(3)
    await create_login_lock(email="lee@kindoc.care")

    response = await client.delete(
        f"{_ACCOUNTS_URL}/{target.id}/lock",
        headers=headers | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
    )

    assert response.status_code == 204
    assert response.content == b""
    assert not await LoginLock.exists(email="kim@kindoc.care")
    assert not await LoginFailure.exists(email="kim@kindoc.care")
    assert await LoginLock.exists(email="lee@kindoc.care")
    assert (await Account.get(id=target.id)).inactivity_released_at is not None
    [log] = await AuditLog.filter(action=AuditAction.LOGIN_UNLOCKED)
    assert log.target_id == str(target.id)
    assert log.before_value == {"is_locked": True, "is_inactive": True}
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")
    login = await post_login(client, json={"email": "kim@kindoc.care", "password": PASSWORD})
    assert login.status_code == 200


async def test_unlock_account_stopped_account_stays_stopped(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care", is_active=False)

    response = await client.delete(f"{_ACCOUNTS_URL}/{target.id}/lock", headers=headers)

    assert response.status_code == 204
    assert (await Account.get(id=target.id)).is_active is False


async def test_unlock_account_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _manager_headers(client)

    response = await client.delete(f"{_ACCOUNTS_URL}/999999/lock", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_unlock_account_without_manager_permission_returns_403(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=False)
    target = await create_account(email="kim@kindoc.care")
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES)
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.delete(
        f"{_ACCOUNTS_URL}/{target.id}/lock", headers=_bearer(access_token)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_MANAGER_REQUIRED"
    assert await LoginLock.exists(email="kim@kindoc.care")


async def test_create_account_email_already_locked_returns_locked(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    # 없는 아이디로 실패가 쌓여 걸린 잠금은 이메일 기준이라 새 계정에도 이어진다.
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES, email="kim@kindoc.care")

    response = await client.post(_ACCOUNTS_URL, headers=headers, json=_create_body())

    assert response.status_code == 201
    assert response.json()["data"]["isLocked"] is True


async def test_list_accounts_manager_and_login_blocked_filters_return_matching(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    locked_manager = await create_account(email="Kim@kindoc.care", is_account_manager=True)
    await create_account(email="lee@kindoc.care", is_account_manager=True)
    old = await create_account(email="park@kindoc.care")
    await Account.filter(id=old.id).update(
        created_at=datetime.now(UTC) - timedelta(days=91), last_visit_at=None
    )
    await create_login_lock(scope=LoginLockScope.CONSECUTIVE_FAILURES, email="kim@kindoc.care")

    blocked = await client.get(_ACCOUNTS_URL, params={"isLoginBlocked": "true"}, headers=headers)
    blocked_managers = await client.get(
        _ACCOUNTS_URL,
        params={"isLoginBlocked": "true", "isAccountManager": "true"},
        headers=headers,
    )
    not_managers = await client.get(
        _ACCOUNTS_URL, params={"isAccountManager": "false"}, headers=headers
    )

    assert [item["email"] for item in blocked.json()["data"]["items"]] == [
        "Kim@kindoc.care",
        "park@kindoc.care",
    ]
    assert [item["id"] for item in blocked_managers.json()["data"]["items"]] == [locked_manager.id]
    assert blocked_managers.json()["data"]["pageData"]["total"] == 1
    assert [item["email"] for item in not_managers.json()["data"]["items"]] == ["park@kindoc.care"]


async def test_reset_account_totp_manager_returns_204_and_ends_login(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    target = await create_account(email="kim@kindoc.care")
    target_token = await _login(client, "kim@kindoc.care")
    before = await client.get(f"{_ACCOUNTS_URL}/{target.id}", headers=headers)

    response = await client.delete(
        f"{_ACCOUNTS_URL}/{target.id}/totp",
        headers=headers | {"X-Forwarded-For": "198.51.100.9", "User-Agent": "Chrome/1"},
    )

    assert before.json()["data"]["isTotpRegistered"] is True
    assert response.status_code == 204
    assert response.content == b""
    saved = await Account.get(id=target.id)
    assert (saved.totp_secret_encrypted, saved.totp_registered_at, saved.totp_last_used_step) == (
        None,
        None,
        None,
    )
    assert saved.refresh_token_hash == ""
    assert saved.updated_at > target.updated_at
    [log] = await AuditLog.filter(action=AuditAction.TOTP_RESET)
    assert (log.target_id, log.before_value, log.after_value) == (str(target.id), None, None)
    assert (log.ip_address, log.user_agent) == ("198.51.100.9", "Chrome/1")
    # 그 계정의 로그인은 끝났다.
    me = await client.get(_ME_URL, headers=_bearer(target_token))
    assert me.status_code == 401
    # 다시 로그인하면 번호 없이 들어오고, 관리자라 다시 등록해야 한다.
    login = await client.post(
        "/api/v1/auth/login", json={"email": "kim@kindoc.care", "password": PASSWORD}
    )
    assert login.json()["data"]["isTotpSetupRequired"] is True
    detail = await client.get(f"{_ACCOUNTS_URL}/{target.id}", headers=headers)
    assert detail.json()["data"]["isTotpRegistered"] is False


async def test_reset_account_totp_unregistered_returns_204_without_change(
    client: AsyncClient,
) -> None:
    headers = await _manager_headers(client)
    center = await create_checkup_center()
    target = await create_account(
        email="kim@kindoc.care", account_role=AccountRole.USER, center_id=center.id
    )
    target_token = await _login(client, "kim@kindoc.care")

    response = await client.delete(f"{_ACCOUNTS_URL}/{target.id}/totp", headers=headers)

    assert response.status_code == 204
    assert not await AuditLog.filter(action=AuditAction.TOTP_RESET).exists()
    # 바꾼 것이 없으므로 그 계정의 로그인도 그대로다.
    me = await client.get(_ME_URL, headers=_bearer(target_token))
    assert me.status_code == 200


async def test_reset_account_totp_own_account_returns_422(client: AsyncClient) -> None:
    headers = await _manager_headers(client)
    manager = await Account.get(email="admin@kindoc.care")

    response = await client.delete(f"{_ACCOUNTS_URL}/{manager.id}/totp", headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OWN_ACCOUNT_CHANGE_NOT_ALLOWED"
    assert (await Account.get(id=manager.id)).totp_registered_at is not None


async def test_reset_account_totp_unknown_id_returns_404(client: AsyncClient) -> None:
    headers = await _manager_headers(client)

    response = await client.delete(f"{_ACCOUNTS_URL}/999999/totp", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_reset_account_totp_without_manager_permission_returns_403(
    client: AsyncClient,
) -> None:
    await create_account(email="admin@kindoc.care", is_account_manager=False)
    target = await create_account(email="kim@kindoc.care")
    access_token = await _login(client, "admin@kindoc.care")

    response = await client.delete(
        f"{_ACCOUNTS_URL}/{target.id}/totp", headers=_bearer(access_token)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_MANAGER_REQUIRED"
    assert (await Account.get(id=target.id)).totp_registered_at is not None


async def test_reset_account_totp_hospital_account_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await create_account(
        email="kim@kindoc.care",
        account_role=AccountRole.USER,
        center_id=center.id,
        is_account_manager=True,
    )
    target = await create_account(email="admin@kindoc.care")
    access_token = await _login(client, "kim@kindoc.care")

    response = await client.delete(
        f"{_ACCOUNTS_URL}/{target.id}/totp", headers=_bearer(access_token)
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"
