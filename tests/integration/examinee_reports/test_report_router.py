"""수검자 보고서 조회 API 통합 테스트 — 본인인증 쿠키로 지금 검진 결과의 보고서를 연다."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx import AsyncClient

from app.db.models import (
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultHealthAge,
    CheckupResultSummary,
    ExamineeAccessLog,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import SendState, SummaryKind
from app.enums.examinee_reports import ExamineeReportType
from app.enums.health_ages import HealthAgeOrgan
from app.examinee_reports.repository import ExamineeReportRepository
from app.examinee_reports.router import EXAMINEE_COOKIE_NAME
from app.lib.tokens import encode_access_token, encode_examinee_token
from tests.conftest import TEST_JWT_SECRET
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)
from tests.integration.conftest import FakeHealthAge, health_age
from tests.logins import post_login

_URL = "/api/v1/examinee-reports/follow-up"


@pytest.fixture
async def checkup_result() -> CheckupResult:
    """검사값 55, 병원 소견, 간 건강나이가 있고 발송한 적 없는 결과."""
    checkup_result = await create_checkup_result()
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await create_checkup_result_detail(checkup_result=checkup_result)
    await SmallCheckup.all().update(precaution="8시간 금식", gender=3)
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )
    await CheckupResultHealthAge.create(
        checkup_result=checkup_result, organ=HealthAgeOrgan.HEPATO, health_age=50.1, peer_rank=37
    )
    return checkup_result


def _expires_at(minutes: int = 30) -> datetime:
    return datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=minutes)


def _token(
    report_key: str,
    expires_at: datetime | None = None,
    report_type: ExamineeReportType = ExamineeReportType.FOLLOW_UP,
) -> str:
    return encode_examinee_token(
        report_type=report_type,
        report_key=report_key,
        expires_at=expires_at or _expires_at(),
        secret=TEST_JWT_SECRET,
    )


async def _get_report(client: AsyncClient, report_key: str, token: str | None) -> httpx.Response:
    headers = {} if token is None else {"Cookie": f"{EXAMINEE_COOKIE_NAME}={token}"}
    return await client.get(f"{_URL}/{report_key}/report", headers=headers)


def _values(data: dict[str, Any]) -> list[str]:
    return [item["value"] for group in data["resultGroups"] for item in group["items"]]


def _health_ages(data: dict[str, Any]) -> dict[str, float]:
    return {item["organ"]: item["healthAge"] for item in data["healthAges"]}


async def _get_follow_up_report(
    client: AsyncClient, checkup_result: CheckupResult
) -> dict[str, Any]:
    account = await create_account(
        account_role=AccountRole.USER, center_id=checkup_result.center_id
    )
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    response = await client.get(
        f"/api/v1/follow-up-reports/{checkup_result.id}",
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )
    data: dict[str, Any] = response.json()["data"]
    return data


async def _logs() -> list[tuple[int, str]]:
    return [(log.checkup_result_id, log.action) for log in await ExamineeAccessLog.all()]


async def test_get_report_returns_same_content_as_follow_up_report_and_records_view(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    expires_at = _expires_at(minutes=10)

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key, expires_at)
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # 열어도 본인인증 시간이 늘지 않는다
    assert datetime.fromisoformat(data.pop("expiresAt")) == expires_at
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    assert await _logs() == [(checkup_result.id, "VIEW")]
    for identity in ("1980-01-02", "01012345678", checkup_result.result_key):
        assert identity not in response.text
    # 병원 담당자가 보는 추적관찰 보고서와 칸·값이 모두 같고 검진 결과 번호만 없다
    follow_up_report = await _get_follow_up_report(client, checkup_result)
    assert follow_up_report.pop("id") == checkup_result.id
    assert data == follow_up_report
    assert (data["target"]["name"], data["hospitalSummary"]) == ("홍길동", "병원 소견")
    assert (_values(data), len(data["healthAges"])) == (["55"], 1)
    item = data["resultGroups"][0]["items"][0]
    assert (item["precaution"], item["targetGender"]) == ("8시간 금식", 3)


async def test_get_report_shows_values_edited_after_first_view(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    token = _token(checkup_result.result_key)

    before = await _get_report(client, checkup_result.result_key, token)
    await CheckupResultDetail.filter(checkup_result_id=checkup_result.id).update(value="95")
    after = await _get_report(client, checkup_result.result_key, token)

    assert (_values(before.json()["data"]), _values(after.json()["data"])) == (["55"], ["95"])
    # 열 때마다 남긴다
    assert await _logs() == [(checkup_result.id, "VIEW")] * 2


@pytest.mark.parametrize("send_state", [None, *SendState])
async def test_get_report_opens_in_any_send_state(
    client: AsyncClient, checkup_result: CheckupResult, send_state: SendState | None
) -> None:
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result.id).update(
        send_state=send_state
    )

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key)
    )

    assert response.status_code == 200, response.text


async def test_get_report_fills_only_missing_health_ages(
    client: AsyncClient, checkup_result: CheckupResult, health_age_server: FakeHealthAge
) -> None:
    health_age_server.organs = {"hepato": health_age(99.0), "nephro": health_age(45.0)}

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key)
    )

    assert response.status_code == 200, response.text
    # 저장된 간은 그대로 두고 비어 있던 신장만 채운다
    assert _health_ages(response.json()["data"]) == {"NEPHRO": 45.0, "HEPATO": 50.1}


async def test_get_report_opens_when_health_age_server_fails(
    client: AsyncClient, checkup_result: CheckupResult, health_age_server: FakeHealthAge
) -> None:
    health_age_server.status_code = 500

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key)
    )

    assert response.status_code == 200, response.text
    assert len(health_age_server.requests) == 1
    assert _health_ages(response.json()["data"]) == {"HEPATO": 50.1}


def _no_token(_report_key: str) -> None:
    return None


def _expired_token(report_key: str) -> str:
    return _token(report_key, _expires_at(minutes=-1))


def _other_report_token(_report_key: str) -> str:
    return _token("3f2b8c1e-9a4d-4c7b-8e21-5d6f0a9b1c2d")


def _evaluation_report_token(report_key: str) -> str:
    # 유소견 보고서의 본인인증은 연락처를 보지 않아 추적관찰 보고서에 쓸 수 없다
    return _token(report_key, report_type=ExamineeReportType.EVALUATION)


def _account_token(report_key: str) -> str:
    return encode_access_token(
        user_key=report_key,
        refresh_token_hash="9f2c" * 16,
        expires_at=_expires_at(),
        secret=TEST_JWT_SECRET,
    )


@pytest.mark.parametrize(
    "make_token",
    [_no_token, _expired_token, _other_report_token, _evaluation_report_token, _account_token],
)
async def test_get_report_without_verification_returns_401_without_record(
    client: AsyncClient, checkup_result: CheckupResult, make_token: Any
) -> None:
    response = await _get_report(
        client, checkup_result.result_key, make_token(checkup_result.result_key)
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "IDENTITY_VERIFICATION_REQUIRED"
    # 본인인증하기 전에는 이름을 알려 주지 않는다
    assert "홍길동" not in response.text
    assert await _logs() == []


async def test_get_report_with_admin_login_returns_401(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    account = await create_account()
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})

    response = await client.get(
        f"{_URL}/{checkup_result.result_key}/report",
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )

    assert response.status_code == 401


async def test_get_report_after_two_years_returns_404(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    # 본인인증한 뒤 30분 안에 볼 수 있는 기간이 끝나도 닫힌다
    await CheckupResult.filter(id=checkup_result.id).update(
        created_at=datetime.now(UTC) - timedelta(days=731)
    )

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key)
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "EXAMINEE_REPORT_NOT_FOUND"
    assert await _logs() == []


async def test_get_report_is_not_shown_when_record_fails(
    client: AsyncClient, checkup_result: CheckupResult, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        ExamineeReportRepository, "create_access_log", AsyncMock(side_effect=RuntimeError)
    )

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key)
    )

    assert response.status_code == 500
    assert "병원 소견" not in response.text
