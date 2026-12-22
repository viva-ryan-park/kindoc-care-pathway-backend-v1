"""관리자의 열람 사유 등록과 상세 열람 막기 (보안 기준서 4절)."""

from http.cookies import SimpleCookie
from typing import Any

import pytest
from httpx import AsyncClient, Response

from app.auth.router import REFRESH_COOKIE_NAME
from app.db.models import AccessLog, AccessReasonRecord, Account
from app.enums.access_logs import AccessAction, AccessReason
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import create_checkup_result_dispatch
from tests.logins import post_login

_DETAIL_PATHS = ("{id}", "{id}/evaluations")


def _url(checkup_result_id: int) -> str:
    return f"/api/v1/checkup-results/{checkup_result_id}/access-reasons"


async def _login(client: AsyncClient, account: Account) -> Response:
    return await post_login(client, json={"email": account.email, "password": PASSWORD})


async def _admin(client: AsyncClient) -> tuple[Account, dict[str, str]]:
    admin = await create_account(account_role=AccountRole.ADMIN)
    response = await _login(client, admin)
    return admin, {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _register(
    client: AsyncClient, headers: dict[str, str], checkup_result_id: int, body: dict[str, Any]
) -> Response:
    return await client.post(_url(checkup_result_id), headers=headers, json=body)


async def _detail(
    client: AsyncClient, headers: dict[str, str], checkup_result_id: int, path: str
) -> Response:
    return await client.get(
        "/api/v1/checkup-results/" + path.format(id=checkup_result_id), headers=headers
    )


async def test_register_access_reason_saves_reason_for_current_login(
    client: AsyncClient,
) -> None:
    dispatch = await create_checkup_result_dispatch()
    admin, headers = await _admin(client)

    response = await _register(
        client,
        headers,
        dispatch.checkup_result_id,
        {"reasonCode": "ETC", "reasonDetail": "  보험 청구 확인  "},
    )

    assert response.status_code == 201
    assert response.json()["data"] is None
    saved = await AccessReasonRecord.get()
    logged_in = await Account.get(id=admin.id)
    assert (saved.account_id, saved.checkup_result_id, saved.logged_in_at) == (
        admin.id,
        dispatch.checkup_result_id,
        logged_in.logged_in_at,
    )
    assert (saved.reason_code, saved.reason_detail) == (AccessReason.ETC, "보험 청구 확인")
    assert await AccessLog.all().count() == 0


@pytest.mark.parametrize("path", _DETAIL_PATHS)
async def test_get_detail_admin_after_reason_records_view_with_reason(
    client: AsyncClient, path: str
) -> None:
    dispatch = await create_checkup_result_dispatch()
    _, headers = await _admin(client)
    await _register(client, headers, dispatch.checkup_result_id, {"reasonCode": "ERROR_CHECK"})

    first = await _detail(client, headers, dispatch.checkup_result_id, path)
    second = await _detail(client, headers, dispatch.checkup_result_id, path)

    assert (first.status_code, second.status_code) == (200, 200)
    logs = await AccessLog.filter(action=AccessAction.VIEW).order_by("id")
    assert [(log.reason_code, log.reason_detail) for log in logs] == [
        (AccessReason.ERROR_CHECK, None),
        (AccessReason.ERROR_CHECK, None),
    ]


@pytest.mark.parametrize("path", _DETAIL_PATHS)
async def test_get_detail_admin_without_reason_returns_403_without_access_log(
    client: AsyncClient, path: str
) -> None:
    dispatch = await create_checkup_result_dispatch()
    _, headers = await _admin(client)

    response = await _detail(client, headers, dispatch.checkup_result_id, path)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"
    assert await AccessLog.all().count() == 0


async def test_get_detail_admin_reason_for_other_result_returns_403(
    client: AsyncClient,
) -> None:
    dispatch = await create_checkup_result_dispatch()
    other = await create_checkup_result_dispatch()
    _, headers = await _admin(client)
    await _register(client, headers, other.checkup_result_id, {"reasonCode": "ERROR_CHECK"})

    response = await _detail(client, headers, dispatch.checkup_result_id, "{id}")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"


async def test_get_detail_admin_reason_of_other_admin_returns_403(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    _, other_headers = await _admin(client)
    await _register(
        client, other_headers, dispatch.checkup_result_id, {"reasonCode": "ERROR_CHECK"}
    )
    _, headers = await _admin(client)

    response = await _detail(client, headers, dispatch.checkup_result_id, "{id}")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"


async def test_get_detail_admin_after_login_again_returns_403(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    admin, headers = await _admin(client)
    await _register(client, headers, dispatch.checkup_result_id, {"reasonCode": "ERROR_CHECK"})

    response = await post_login(
        client, json={"email": admin.email, "password": PASSWORD, "isForce": True}
    )
    new_headers = {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}
    detail = await _detail(client, new_headers, dispatch.checkup_result_id, "{id}")

    assert detail.status_code == 403
    assert detail.json()["error"]["code"] == "ACCESS_REASON_REQUIRED"


async def test_get_detail_admin_after_refresh_keeps_reason(client: AsyncClient) -> None:
    # 토큰 갱신은 같은 로그인이다. 사유를 다시 받지 않는다.
    dispatch = await create_checkup_result_dispatch()
    admin = await create_account(account_role=AccountRole.ADMIN)
    login = await _login(client, admin)
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}
    await _register(client, headers, dispatch.checkup_result_id, {"reasonCode": "ERROR_CHECK"})
    cookie = SimpleCookie(login.headers["set-cookie"])[REFRESH_COOKIE_NAME].value

    refreshed = await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE_NAME}={cookie}"}
    )
    new_headers = {"Authorization": f"Bearer {refreshed.json()['data']['accessToken']}"}
    detail = await _detail(client, new_headers, dispatch.checkup_result_id, "{id}")

    assert refreshed.status_code == 200
    assert detail.status_code == 200


async def test_get_detail_admin_registered_twice_records_latest_reason(
    client: AsyncClient,
) -> None:
    dispatch = await create_checkup_result_dispatch()
    _, headers = await _admin(client)
    await _register(client, headers, dispatch.checkup_result_id, {"reasonCode": "ERROR_CHECK"})
    await _register(
        client,
        headers,
        dispatch.checkup_result_id,
        {"reasonCode": "CORRECTION_REQUEST", "reasonDetail": "이름 정정"},
    )

    await _detail(client, headers, dispatch.checkup_result_id, "{id}")

    log = await AccessLog.get(action=AccessAction.VIEW)
    assert (log.reason_code, log.reason_detail) == (AccessReason.CORRECTION_REQUEST, "이름 정정")


@pytest.mark.parametrize("path", _DETAIL_PATHS)
async def test_get_detail_hospital_user_without_reason_records_view_without_reason(
    client: AsyncClient, path: str
) -> None:
    center = await create_checkup_center()
    dispatch = await create_checkup_result_dispatch()
    await dispatch.checkup_result.filter(id=dispatch.checkup_result_id).update(center_id=center.id)
    user = await create_account(account_role=AccountRole.USER, center_id=center.id)
    login = await _login(client, user)
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    response = await _detail(client, headers, dispatch.checkup_result_id, path)

    assert response.status_code == 200
    # 모델 타입이 null 을 모르므로 DB 조건으로 본다.
    assert (
        await AccessLog.filter(
            action=AccessAction.VIEW, reason_code__isnull=True, reason_detail__isnull=True
        ).count()
        == 1
    )


async def test_register_access_reason_hospital_user_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    dispatch = await create_checkup_result_dispatch()
    user = await create_account(account_role=AccountRole.USER, center_id=center.id)
    login = await _login(client, user)
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    response = await _register(
        client, headers, dispatch.checkup_result_id, {"reasonCode": "ERROR_CHECK"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"
    assert await AccessReasonRecord.all().count() == 0


async def test_register_access_reason_unknown_result_returns_404(client: AsyncClient) -> None:
    _, headers = await _admin(client)

    response = await _register(client, headers, 999999, {"reasonCode": "ERROR_CHECK"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHECKUP_RESULT_NOT_FOUND"
    assert await AccessReasonRecord.all().count() == 0


async def test_register_access_reason_without_login_returns_401(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()

    response = await client.post(
        _url(dispatch.checkup_result_id), json={"reasonCode": "ERROR_CHECK"}
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {"reasonCode": "ETC"},
        {"reasonCode": "ETC", "reasonDetail": "   "},
        {"reasonCode": "ERROR_CHECK", "reasonDetail": "가" * 256},
        {"reasonCode": "TREATMENT"},
        {},
        {"reason_code": "ERROR_CHECK"},
    ],
)
async def test_register_access_reason_invalid_body_returns_400(
    client: AsyncClient, body: dict[str, Any]
) -> None:
    dispatch = await create_checkup_result_dispatch()
    _, headers = await _admin(client)

    response = await _register(client, headers, dispatch.checkup_result_id, body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert await AccessReasonRecord.all().count() == 0


async def test_register_access_reason_detail_255_chars_saves(client: AsyncClient) -> None:
    dispatch = await create_checkup_result_dispatch()
    _, headers = await _admin(client)

    response = await _register(
        client,
        headers,
        dispatch.checkup_result_id,
        {"reasonCode": "CUSTOMER_INQUIRY", "reasonDetail": "가" * 255},
    )

    assert response.status_code == 201
    saved = await AccessReasonRecord.get()
    assert saved.reason_detail == "가" * 255
