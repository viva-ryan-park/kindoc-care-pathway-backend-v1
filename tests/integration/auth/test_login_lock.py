"""로그인 잠금 통합 테스트 — HTTP 로그인을 거듭해 잠금 응답, 풀림, 감사 기록을 실제 DB 로 본다."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient, Response

from app.db.models import AuditLog, LoginFailure, LoginLock
from app.enums.audit_logs import AuditAction
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.login_locks import create_login_failures
from tests.logins import post_login

_EMAIL = "kim@kindoc.care"
_IP = "203.0.113.7"
_WRONG_PASSWORD = "wrong-password"  # pragma: allowlist secret


async def _login(
    client: AsyncClient,
    *,
    email: str = _EMAIL,
    password: str = PASSWORD,
    ip: str = _IP,
) -> Response:
    return await post_login(
        client,
        json={"email": email, "password": password, "isForce": True},
        headers={"X-Forwarded-For": ip},
    )


async def _fail(client: AsyncClient, times: int, **kwargs: str) -> Response:
    response = None
    for _ in range(times):
        response = await _login(client, password=_WRONG_PASSWORD, **kwargs)
    assert response is not None
    return response


def _error(response: Response) -> tuple[int, str, object]:
    error = response.json()["error"]
    return response.status_code, error["code"], error["details"]


async def test_login_fifth_failure_same_ip_returns_422_login_locked(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    fourth = await _fail(client, 4)

    fifth = await _fail(client, 1)

    assert (fourth.status_code, fourth.json()["error"]["code"]) == (401, "LOGIN_FAILED")
    assert fourth.json()["error"]["details"] is None
    assert _error(fifth) == (422, "LOGIN_LOCKED", [{"retryAfterMinutes": 10}])


async def test_login_ip_locked_rejects_correct_password_only_from_that_ip(
    client: AsyncClient,
) -> None:
    await create_account(email=_EMAIL)
    await _fail(client, 5)

    same_ip = await _login(client)
    other_ip = await _login(client, ip="198.51.100.9")

    assert _error(same_ip)[:2] == (422, "LOGIN_LOCKED")
    assert other_ip.status_code == 200


async def test_login_tenth_failure_any_ip_locks_everywhere(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await _fail(client, 4, ip="192.0.2.1")
    await _fail(client, 4, ip="192.0.2.2")
    await _fail(client, 1, ip="192.0.2.3")

    tenth = await _fail(client, 1, ip="192.0.2.3")
    elsewhere = await _login(client, ip="192.0.2.99")

    assert _error(tenth) == (422, "LOGIN_LOCKED", [{"retryAfterMinutes": 30}])
    assert _error(elsewhere)[:2] == (422, "LOGIN_LOCKED")


async def test_login_twentieth_failure_returns_422_account_locked(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await create_login_failures(19, ago=timedelta(days=1))

    twentieth = await _fail(client, 1)
    later = await _login(client, ip="198.51.100.9")

    assert _error(twentieth) == (422, "ACCOUNT_LOCKED", None)
    assert _error(later) == (422, "ACCOUNT_LOCKED", None)


async def test_login_unknown_email_locks_same_as_existing(client: AsyncClient) -> None:
    await _fail(client, 4, email="nobody@kindoc.care")

    fifth = await _fail(client, 1, email="nobody@kindoc.care")

    assert _error(fifth) == (422, "LOGIN_LOCKED", [{"retryAfterMinutes": 10}])


async def test_login_lock_ended_allows_login(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await _fail(client, 5)
    # 10분이 지난 것으로 만든다.
    past = datetime.now(UTC) - timedelta(minutes=11)
    await LoginLock.all().update(locked_until=past)
    await LoginFailure.all().update(failed_at=past)

    response = await _login(client)

    assert response.status_code == 200


async def test_login_success_clears_failures(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await _fail(client, 4)

    await _login(client)
    after = await _fail(client, 4)

    assert await LoginFailure.filter(email=_EMAIL).count() == 4
    assert after.json()["error"]["code"] == "LOGIN_FAILED"


async def test_login_stopped_account_wrong_password_counts_failure(client: AsyncClient) -> None:
    # 사용 중지 계정도 틀린 비밀번호는 실패로 센다. 상태는 맞는 비밀번호에만 알린다.
    await create_account(email=_EMAIL, is_active=False)

    fifth = await _fail(client, 5)

    assert _error(fifth)[:2] == (422, "LOGIN_LOCKED")


async def test_login_lock_saves_failed_locked_and_rejected_logs(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)
    await _fail(client, 5)

    await _login(client)

    locked = await AuditLog.get(action=AuditAction.LOGIN_LOCKED)
    assert (locked.reason, locked.target_id, locked.login_email) == (
        "EMAIL_AND_IP",
        str(account.id),
        _EMAIL,
    )
    assert locked.after_value is not None
    assert locked.after_value["locked_until"] is not None
    assert await AuditLog.filter(action=AuditAction.LOGIN_FAILED).count() == 5
    rejected = await AuditLog.get(action=AuditAction.LOGIN_REJECTED)
    assert (rejected.reason, rejected.target_id) == ("LOCKED", str(account.id))


async def test_login_account_locked_saves_consecutive_failures_logs(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await create_login_failures(19, ago=timedelta(days=1))
    await _fail(client, 1)

    await _login(client)

    locked = await AuditLog.get(action=AuditAction.LOGIN_LOCKED)
    assert (locked.reason, locked.after_value) == ("CONSECUTIVE_FAILURES", {"locked_until": None})
    rejected = await AuditLog.get(action=AuditAction.LOGIN_REJECTED)
    assert rejected.reason == "CONSECUTIVE_FAILURES"
