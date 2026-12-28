"""수검자 본인인증 API 통합 테스트 — HTTP 요청부터 DB 까지. 포트원만 흉내 낸다."""

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import get_settings
from app.db.models import (
    CheckupResult,
    CheckupResultDispatch,
    ExamineeAccessLog,
)
from app.examinee_reports.router import EXAMINEE_COOKIE_NAME
from app.integrations.portone.client import PortoneClient
from app.integrations.portone.dependencies import get_portone_client
from app.lib.tokens import decode_examinee_token
from tests.conftest import TEST_JWT_SECRET
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_results import create_checkup_result, create_checkup_result_dispatch
from tests.logins import post_login

_URL = "/api/v1/examinee-reports/follow-up"
_VERIFICATION_ID = "imp_123456789012"


class _FakePortone:
    """포트원 대신 인증한 사람을 돌려준다. 기본은 더미 수검자 본인이다."""

    def __init__(self) -> None:
        self.person: dict[str, Any] = {
            "certified": True,
            "name": "홍길동",
            "birthday": "1980-01-02",
            "gender": "male",
            "phone": "01012345678",
        }
        self.status_code = 200
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "response": {"access_token": "token"}})
        return httpx.Response(self.status_code, json={"code": 0, "response": self.person})

    def client(self, api_key: str | None = "unit-test-only-key") -> PortoneClient:
        return PortoneClient(
            api_key=api_key,
            api_secret="unit-test-only-secret",  # pragma: allowlist secret
            connect_timeout_seconds=1,
            read_timeout_seconds=1,
            delete_after_read=False,
            transport=httpx.MockTransport(self.handle),
        )


@pytest.fixture
def portone(app: FastAPI) -> Iterator[_FakePortone]:
    fake = _FakePortone()
    app.dependency_overrides[get_portone_client] = lambda: fake.client()
    yield fake
    app.dependency_overrides.pop(get_portone_client, None)


@pytest.fixture
def local_verification(app: FastAPI) -> Iterator[None]:
    settings = get_settings().model_copy(update={"examinee_local_verification_enabled": True})
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture
async def checkup_result() -> CheckupResult:
    """발송한 적 없는 결과. 발송 상태와 관계없이 열린다."""
    center = await create_checkup_center(name_kor="강남센터")
    checkup_result = await create_checkup_result(center=center)
    await create_checkup_result_dispatch(checkup_result=checkup_result)
    return checkup_result


async def _verify(
    client: AsyncClient, report_key: str, verification_id: str = _VERIFICATION_ID
) -> httpx.Response:
    return await client.post(
        f"{_URL}/{report_key}/identity-verifications", json={"verificationId": verification_id}
    )


async def _logs() -> list[tuple[int, str]]:
    return [(log.checkup_result_id, log.action) for log in await ExamineeAccessLog.all()]


async def test_get_entrance_returns_only_center_name(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    response = await client.get(f"{_URL}/{checkup_result.result_key}")

    assert response.status_code == 200
    assert response.json()["data"] == {"centerName": "강남센터"}


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("GET", ""), ("POST", "/identity-verifications"), ("GET", "/report")],
)
async def test_path_without_report_type_returns_404(
    client: AsyncClient, checkup_result: CheckupResult, method: str, suffix: str
) -> None:
    response = await client.request(
        method, f"/api/v1/examinee-reports/{checkup_result.result_key}{suffix}"
    )

    assert response.status_code == 404


async def test_verify_identity_sets_cookie_for_thirty_minutes(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone
) -> None:
    before = datetime.now(UTC).replace(microsecond=0)

    response = await _verify(client, checkup_result.result_key)

    assert response.status_code == 201, response.text
    expires_at = datetime.fromisoformat(response.json()["data"]["expiresAt"])
    assert timedelta(minutes=30) <= expires_at - before <= timedelta(minutes=30, seconds=5)
    [cookie] = response.headers.get_list("set-cookie")
    name_and_token, *attributes = cookie.split("; ")
    name, token = name_and_token.split("=", 1)
    assert name == EXAMINEE_COOKIE_NAME
    assert {attribute.lower() for attribute in attributes} == {
        "httponly",
        "secure",
        "samesite=strict",
        "max-age=1800",
        f"path=/api/v1/examinee-reports/follow-up/{checkup_result.result_key}",
    }
    claims = decode_examinee_token(token, TEST_JWT_SECRET)
    assert (claims.report_key, claims.expires_at) == (checkup_result.result_key, expires_at)
    # 토큰은 쿠키로만 준다
    assert token not in response.text
    assert portone.requests[-1].url.path == f"/certifications/{_VERIFICATION_ID}"
    assert await _logs() == []


@pytest.mark.parametrize(
    "different",
    [
        {"name": "홍길순"},
        {"birthday": "1980-01-03"},
        {"gender": "female"},
        {"phone": "01012345679"},
    ],
)
async def test_verify_identity_any_different_value_returns_403_and_records(
    client: AsyncClient,
    checkup_result: CheckupResult,
    portone: _FakePortone,
    different: dict[str, str],
) -> None:
    portone.person |= different

    response = await _verify(client, checkup_result.result_key)

    assert response.status_code == 403
    error = response.json()["error"]
    # 어떤 값이 다른지 알려 주지 않는다
    assert (error["code"], error["details"]) == ("EXAMINEE_IDENTITY_MISMATCH", None)
    assert "set-cookie" not in response.headers
    assert await _logs() == [(checkup_result.id, "IDENTITY_MISMATCH")]


@pytest.mark.parametrize("missing", ["target_birthday", "target_gender"])
async def test_verify_identity_missing_saved_value_returns_403(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone, missing: str
) -> None:
    await CheckupResult.filter(id=checkup_result.id).update(**{missing: None})

    response = await _verify(client, checkup_result.result_key)

    assert response.status_code == 403


async def test_verify_identity_ignores_phone_hyphen_and_name_case(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone
) -> None:
    await CheckupResult.filter(id=checkup_result.id).update(
        target_name="John Kim", target_gender=2, target_birthday=date(1990, 3, 4)
    )
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result.id).update(
        target_phone="010-9999-8888"
    )
    portone.person |= {
        "name": "JOHN KIM",
        "gender": "female",
        "birthday": "1990-03-04",
        "phone": "01099998888",
    }

    response = await _verify(client, checkup_result.result_key)

    assert response.status_code == 201, response.text


async def test_verify_identity_portone_failure_returns_502_without_record(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone
) -> None:
    portone.status_code = 404

    response = await _verify(client, checkup_result.result_key)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "IDENTITY_VERIFICATION_FAILED"
    assert "set-cookie" not in response.headers
    assert await _logs() == []


async def _unknown(_checkup_result: CheckupResult) -> str:
    return "3f2b8c1e-9a4d-4c7b-8e21-5d6f0a9b1c2d"


async def _expired(checkup_result: CheckupResult) -> str:
    await CheckupResult.filter(id=checkup_result.id).update(
        created_at=datetime.now(UTC) - timedelta(days=731)
    )
    return checkup_result.result_key


@pytest.mark.parametrize("given", [_unknown, _expired])
async def test_not_viewable_report_returns_same_404_without_portone(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone, given: Any
) -> None:
    report_key = await given(checkup_result)

    responses = [
        await client.get(f"{_URL}/{report_key}"),
        await _verify(client, report_key),
    ]

    for response in responses:
        assert response.status_code == 404
        # 왜 볼 수 없는지 알려 주지 않는다
        error = response.json()["error"]
        assert (error["code"], error["message"], error["details"]) == (
            "EXAMINEE_REPORT_NOT_FOUND",
            "볼 수 있는 보고서가 없습니다.",
            None,
        )
    assert portone.requests == []


async def test_report_registered_two_years_ago_is_viewable(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    await CheckupResult.filter(id=checkup_result.id).update(
        created_at=datetime.now(UTC) - timedelta(days=730)
    )

    response = await client.get(f"{_URL}/{checkup_result.result_key}")

    assert response.status_code == 200


@pytest.mark.usefixtures("local_verification")
@pytest.mark.parametrize(
    ("verification_id", "status_code"),
    [("local-match", 201), ("local-mismatch", 403), (_VERIFICATION_ID, 502)],
)
async def test_local_verification_without_portone_key(
    client: AsyncClient, checkup_result: CheckupResult, verification_id: str, status_code: int
) -> None:
    response = await _verify(client, checkup_result.result_key, verification_id)

    assert response.status_code == status_code


@pytest.mark.usefixtures("local_verification")
async def test_local_verification_with_portone_key_uses_portone(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone
) -> None:
    portone.status_code = 404

    response = await _verify(client, checkup_result.result_key, "local-match")

    assert response.status_code == 502
    assert portone.requests != []


async def test_local_match_is_rejected_when_local_verification_is_off(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    # 포트원 키도 로컬 통과도 없다. 실행 환경 설정이 빠진 배포와 같다
    response = await _verify(client, checkup_result.result_key, "local-match")

    assert response.status_code == 502
    assert "set-cookie" not in response.headers


async def test_examinee_token_is_not_accepted_as_account_token(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone
) -> None:
    response = await _verify(client, checkup_result.result_key)
    match = re.match(rf"{EXAMINEE_COOKIE_NAME}=([^;]+)", response.headers["set-cookie"])
    assert match is not None

    account_api = await client.get(
        f"/api/v1/follow-up-reports/{checkup_result.id}",
        headers={"Authorization": f"Bearer {match[1]}"},
    )

    assert account_api.status_code == 401


async def test_account_login_does_not_replace_identity_verification(
    client: AsyncClient, checkup_result: CheckupResult, portone: _FakePortone
) -> None:
    account = await create_account()
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    portone.person["name"] = "홍길순"

    response = await client.post(
        f"{_URL}/{checkup_result.result_key}/identity-verifications",
        json={"verificationId": _VERIFICATION_ID},
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )

    assert response.status_code == 403
