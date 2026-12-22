"""로그인 2차 인증 번호 확인 통합 테스트 — 번호 요구, 틀림·재사용, 실패 횟수와 잠금, 감사 기록."""

from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from httpx import AsyncClient, Response

from app.db.models import Account, AuditLog, LoginFailure
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditReason
from tests.factories.accounts import PASSWORD, TOTP_SECRET, create_account
from tests.factories.checkup_centers import create_checkup_center

_LOGIN_URL = "/api/v1/auth/login"
_EMAIL = "kim@kindoc.care"
_WRONG_PASSWORD = "wrong-password"  # pragma: allowlist secret


def _code(offset_seconds: int = 0) -> str:
    return pyotp.TOTP(TOTP_SECRET).at(datetime.now(UTC) + timedelta(seconds=offset_seconds))


def _wrong_code() -> str:
    # 앞뒤 1구간 어느 번호와도 겹치지 않는 번호
    valid = {_code(-30), _code(), _code(30)}
    return next(f"{number:06d}" for number in range(1_000_000) if f"{number:06d}" not in valid)


async def _login(
    client: AsyncClient,
    totp_code: str | None = None,
    *,
    password: str = PASSWORD,
    is_force: bool = False,
) -> Response:
    body: dict[str, object] = {"email": _EMAIL, "password": password, "isForce": is_force}
    if totp_code is not None:
        body["totpCode"] = totp_code
    return await client.post(_LOGIN_URL, json=body)


def _error_code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def _failure_count() -> int:
    return await LoginFailure.filter(email=_EMAIL).count()


async def test_login_registered_without_code_returns_401_totp_required_without_count(
    client: AsyncClient,
) -> None:
    await create_account(email=_EMAIL)

    response = await _login(client)

    assert _error_code(response) == (401, "TOTP_REQUIRED")
    assert "set-cookie" not in response.headers
    assert await _failure_count() == 0
    assert await AuditLog.all().count() == 0


async def test_login_registered_valid_code_succeeds_and_records(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)

    response = await _login(client, _code())

    assert response.status_code == 200
    saved = await Account.get(id=account.id)
    assert saved.totp_last_used_step == pyotp.TOTP(TOTP_SECRET).timecode(datetime.now(UTC))
    logs = await AuditLog.all().order_by("id")
    assert [log.action for log in logs] == [AuditAction.LOGIN_SUCCEEDED, AuditAction.TOTP_VERIFIED]
    verified = logs[1]
    assert (verified.actor_account_id, verified.target_id, verified.login_email) == (
        account.id,
        str(account.id),
        _EMAIL,
    )


async def test_login_wrong_code_returns_401_totp_invalid_and_counts(client: AsyncClient) -> None:
    account = await create_account(email=_EMAIL)

    response = await _login(client, _wrong_code())

    assert _error_code(response) == (401, "TOTP_INVALID")
    assert await _failure_count() == 1
    log = await AuditLog.get(action=AuditAction.TOTP_FAILED)
    assert (log.reason, log.target_id, log.actor_account_id) == (
        AuditReason.WRONG_TOTP_CODE,
        str(account.id),
        None,
    )
    assert (await Account.get(id=account.id)).totp_last_used_step is None


async def test_login_used_code_again_returns_401_totp_invalid_reused(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    code = _code()
    first = await _login(client, code)
    access_token = first.json()["data"]["accessToken"]
    await client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {access_token}"})

    again = await _login(client, code)

    assert _error_code(again) == (401, "TOTP_INVALID")
    log = await AuditLog.get(action=AuditAction.TOTP_FAILED)
    assert log.reason == AuditReason.TOTP_REUSED


async def test_login_wrong_password_with_code_returns_login_failed(client: AsyncClient) -> None:
    # 비밀번호를 먼저 본다. 번호가 맞아도 쓴 것으로 남기지 않는다.
    account = await create_account(email=_EMAIL)

    response = await _login(client, _code(), password=_WRONG_PASSWORD)

    assert _error_code(response) == (401, "LOGIN_FAILED")
    assert (await Account.get(id=account.id)).totp_last_used_step is None
    assert not await AuditLog.filter(action=AuditAction.TOTP_FAILED).exists()


async def test_login_wrong_code_keeps_previous_failures_and_locks(client: AsyncClient) -> None:
    # 비밀번호만 맞으면 쌓인 실패를 지우지 않는다. 번호 틀림이 이어서 세어져 다섯 번째에 잠긴다.
    await create_account(email=_EMAIL)
    for _ in range(4):
        await _login(client, password=_WRONG_PASSWORD)

    fifth = await _login(client, _wrong_code())
    correct = await _login(client, _code())

    assert _error_code(fifth) == (422, "LOGIN_LOCKED")
    assert _error_code(correct) == (422, "LOGIN_LOCKED")
    assert await AuditLog.filter(action=AuditAction.LOGIN_LOCKED).count() == 1


async def test_login_required_without_code_keeps_previous_failures(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await _login(client, password=_WRONG_PASSWORD)

    await _login(client)

    assert await _failure_count() == 1


async def test_login_valid_code_clears_previous_failures(client: AsyncClient) -> None:
    await create_account(email=_EMAIL)
    await _login(client, password=_WRONG_PASSWORD)
    await _login(client, _wrong_code())

    response = await _login(client, _code())

    assert response.status_code == 200
    assert await _failure_count() == 0


async def test_login_duplicate_session_then_force_with_same_code_succeeds(
    client: AsyncClient,
) -> None:
    # 중복 로그인으로 거절되면 번호를 쓴 것으로 남기지 않아, 같은 번호로 다시 보낼 수 있다.
    await create_account(email=_EMAIL)
    await _login(client, _code(-30))
    code = _code()

    duplicate = await _login(client, code)
    forced = await _login(client, code, is_force=True)

    assert _error_code(duplicate) == (409, "DUPLICATE_SESSION")
    assert forced.status_code == 200


@pytest.mark.parametrize("totp_code", ["12345", "1234567", "12345a"])
async def test_login_malformed_code_returns_400(client: AsyncClient, totp_code: str) -> None:
    await create_account(email=_EMAIL)

    response = await _login(client, totp_code)

    assert _error_code(response) == (400, "VALIDATION_ERROR")


async def test_login_unregistered_hospital_user_without_code_succeeds(
    client: AsyncClient,
) -> None:
    center = await create_checkup_center()
    await create_account(email=_EMAIL, account_role=AccountRole.USER, center_id=center.id)

    response = await _login(client)

    assert response.status_code == 200
    assert not await AuditLog.filter(action=AuditAction.TOTP_VERIFIED).exists()


async def test_login_registered_hospital_user_requires_code(client: AsyncClient) -> None:
    # 병원 담당자도 스스로 등록하면 그때부터 번호를 확인한다.
    center = await create_checkup_center()
    await create_account(
        email=_EMAIL, account_role=AccountRole.USER, center_id=center.id, is_totp_registered=True
    )

    without_code = await _login(client)
    with_code = await _login(client, _code())

    assert _error_code(without_code) == (401, "TOTP_REQUIRED")
    assert with_code.status_code == 200
