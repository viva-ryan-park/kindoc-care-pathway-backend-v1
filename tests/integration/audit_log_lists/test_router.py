"""변경 기록 목록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient

from app.db.models import AccessLog, Account, AuditLog
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.logins import post_login

_URL = "/api/v1/audit-logs"
# 로그인할 때 남는 기록(지금 시각)과 겹치지 않게 지난 날짜를 쓴다
_PERIOD = {"startDate": "2020-01-01", "endDate": "2020-01-01"}
# 2020-01-01 10:00 KST
_IN_PERIOD = datetime(2020, 1, 1, 1, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _admin(client: AsyncClient) -> tuple[Account, dict[str, str]]:
    admin = await create_account(account_role=AccountRole.ADMIN)
    return admin, await _headers(client, admin)


async def _log(created_at: datetime = _IN_PERIOD, **fields: Any) -> AuditLog:
    values: dict[str, Any] = {
        "actor_type": AuditActorType.ADMIN,
        "action": AuditAction.ACCOUNT_UPDATED,
        "target_type": AuditTargetType.ACCOUNT,
        "target_id": "5",
    }
    log = await AuditLog.create(**(values | fields))
    # created_at 은 저장할 때 지금 시각이 들어가 따로 바꾼다
    await AuditLog.filter(id=log.id).update(created_at=created_at)
    return log


async def _list(client: AsyncClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    response = await client.get(_URL, params=_PERIOD | params, headers=headers)
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


def _ids(data: dict[str, Any]) -> list[int]:
    return [item["id"] for item in data["items"]]


async def test_list_audit_logs_returns_all_fields_newest_first(client: AsyncClient) -> None:
    _, headers = await _admin(client)
    center = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=center.id)
    older = await _log()
    newer = await _log(
        actor_account_id=user.id,
        actor_name="이담당",
        actor_type=AuditActorType.USER,
        center_id=center.id,
        action=AuditAction.CHECKUP_RESULT_UPDATED,
        target_type=AuditTargetType.CHECKUP_RESULT,
        target_id="9001",
        before_value={"before": 1},
        after_value={"changed_fields": ["details"]},
        reason="입력 오류",
        login_email="user@example.com",
        ip_address="203.0.113.7",
        user_agent="Chrome/1",
        request_id="req-1",
    )

    data = await _list(client, headers)

    assert _ids(data) == [newer.id, older.id]
    assert data["items"][0] == {
        "id": newer.id,
        "createdAt": "2020-01-01T10:00:00+09:00",
        "accountId": user.id,
        "actorName": "이담당",
        "actorType": "USER",
        "centerId": center.id,
        "centerName": center.name_kor,
        "action": "CHECKUP_RESULT_UPDATED",
        "targetType": "CHECKUP_RESULT",
        "targetId": "9001",
        "beforeValue": {"before": 1},
        "afterValue": {"changed_fields": ["details"]},
        "reason": "입력 오류",
        "loginEmail": "user@example.com",
        "ipAddress": "203.0.113.7",
        "userAgent": "Chrome/1",
        "requestId": "req-1",
    }
    assert data["items"][1]["centerName"] is None
    assert data["pageData"] == {"page": 1, "pages": 1, "size": 20, "total": 2}


async def test_list_audit_logs_deleted_center_returns_null_name(client: AsyncClient) -> None:
    _, headers = await _admin(client)
    await _log(center_id=987654)

    data = await _list(client, headers)

    assert data["items"][0]["centerId"] == 987654
    assert data["items"][0]["centerName"] is None


@pytest.mark.parametrize(
    ("field", "value", "param"),
    [
        ("center_id", 7, {"centerId": 7}),
        ("action", AuditAction.CENTER_UPDATED, {"action": "CENTER_UPDATED"}),
        ("target_type", AuditTargetType.CHECKUP_CENTER, {"targetType": "CHECKUP_CENTER"}),
        ("target_id", "77", {"targetId": "77"}),
    ],
    ids=["center", "action", "target-type", "target-id"],
)
async def test_list_audit_logs_filters_by_condition(
    client: AsyncClient, field: str, value: Any, param: dict[str, Any]
) -> None:
    _, headers = await _admin(client)
    await _log()
    matched = await _log(**{field: value})

    data = await _list(client, headers, **param)

    assert _ids(data) == [matched.id]


async def test_list_audit_logs_filters_by_account(client: AsyncClient) -> None:
    admin, headers = await _admin(client)
    await _log()
    matched = await _log(actor_account_id=admin.id)

    data = await _list(client, headers, accountId=admin.id)

    assert _ids(data) == [matched.id]


async def test_list_audit_logs_period_is_kst_days(client: AsyncClient) -> None:
    _, headers = await _admin(client)
    # 2020-01-01 0:00 KST 직전, 하루 안 처음·끝, 2020-01-02 0:00 KST
    await _log(datetime(2019, 12, 31, 14, 59, tzinfo=UTC))
    first = await _log(datetime(2019, 12, 31, 15, tzinfo=UTC))
    last = await _log(datetime(2020, 1, 1, 14, 59, tzinfo=UTC))
    await _log(datetime(2020, 1, 1, 15, tzinfo=UTC))

    data = await _list(client, headers)

    assert _ids(data) == [last.id, first.id]


async def test_list_audit_logs_records_log_view(client: AsyncClient) -> None:
    admin, headers = await _admin(client)

    await _list(client, headers, targetType="ACCOUNT")

    log = await AccessLog.get(action=AccessAction.LOG_VIEW)
    assert log.account_id == admin.id
    assert log.detail is not None
    assert (log.detail["log"], log.detail["startDate"], log.detail["targetType"]) == (
        "AUDIT",
        "2020-01-01",
        "ACCOUNT",
    )


async def test_list_audit_logs_hospital_user_returns_403(client: AsyncClient) -> None:
    center = await create_checkup_center()
    user = await create_account(account_role=AccountRole.USER, center_id=center.id)

    response = await client.get(_URL, headers=await _headers(client, user))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"
    assert await AccessLog.all().count() == 0


@pytest.mark.parametrize(
    "params",
    [
        {"startDate": "2020-01-02", "endDate": "2020-01-01"},
        {"actorId": "1"},
        {"action": "UNKNOWN"},
    ],
    ids=["start-after-end", "unknown-name", "unknown-action"],
)
async def test_list_audit_logs_invalid_query_returns_400(
    client: AsyncClient, params: dict[str, str]
) -> None:
    _, headers = await _admin(client)

    response = await client.get(_URL, params=params, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_audit_logs_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_URL)

    assert response.status_code == 401
