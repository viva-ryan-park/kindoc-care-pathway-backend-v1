"""수검자 보고서 조회 API 통합 테스트 — 본인인증 쿠키로 저장된 보고서를 연다."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from httpx import AsyncClient

from app.access_logs.service import AccessLogService
from app.checkup_centers.service import CheckupCenterService
from app.db.models import (
    CheckupResult,
    CheckupResultDetail,
    CheckupResultHealthAge,
    CheckupResultSummary,
    ExamineeAccessLog,
    SentFollowUpReport,
    SmallCheckup,
)
from app.enums.checkup_results import SummaryKind
from app.enums.health_ages import HealthAgeOrgan
from app.examinee_reports.repository import ExamineeReportRepository
from app.examinee_reports.router import EXAMINEE_COOKIE_NAME
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.schemas import FollowUpReportResponse
from app.follow_up_reports.service import FollowUpReportService
from app.health_ages.repository import HealthAgeRepository
from app.health_ages.service import HealthAgeService
from app.integrations.innerpink.health_ages import HealthAgeClient
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer
from app.lib.tokens import encode_access_token, encode_examinee_token
from tests.conftest import TEST_JWT_SECRET
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)
from tests.logins import post_login

_URL = "/api/v1/examinee-reports"
_SENT_AT = datetime(2026, 12, 24, 1, 0, tzinfo=UTC)


@pytest.fixture
def follow_up_report_service() -> FollowUpReportService:
    """발송 코드가 부를 저장 함수를 가진 service."""
    return FollowUpReportService(
        FollowUpReportRepository(),
        AsyncMock(spec=CheckupCenterService),
        AsyncMock(spec=AccessLogService),
        Mock(spec=PreviewTokenIssuer),
        HealthAgeService(HealthAgeRepository(), Mock(spec=HealthAgeClient)),
    )


@pytest.fixture
async def checkup_result(follow_up_report_service: FollowUpReportService) -> CheckupResult:
    """검사값 55, 병원 소견, 간 건강나이를 담아 발송성공한 결과."""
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
    await follow_up_report_service.save_sent_report(checkup_result.id, _SENT_AT)
    return checkup_result


def _expires_at(minutes: int = 30) -> datetime:
    return datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=minutes)


def _token(report_key: str, expires_at: datetime | None = None) -> str:
    return encode_examinee_token(
        report_key=report_key, expires_at=expires_at or _expires_at(), secret=TEST_JWT_SECRET
    )


async def _get_report(client: AsyncClient, report_key: str, token: str | None) -> httpx.Response:
    headers = {} if token is None else {"Cookie": f"{EXAMINEE_COOKIE_NAME}={token}"}
    return await client.get(f"{_URL}/{report_key}/report", headers=headers)


def _values(data: dict[str, Any]) -> list[str]:
    return [item["value"] for group in data["resultGroups"] for item in group["items"]]


async def _logs() -> list[tuple[int, str]]:
    return [(log.checkup_result_id, log.action) for log in await ExamineeAccessLog.all()]


async def test_get_report_returns_sent_report_and_records_view(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    expires_at = _expires_at(minutes=10)

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key, expires_at)
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert datetime.fromisoformat(data.pop("sentAt")) == _SENT_AT
    # 열어도 본인인증 시간이 늘지 않는다
    assert datetime.fromisoformat(data.pop("expiresAt")) == expires_at
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    # 발송할 때 저장한 보고서와 칸·값이 모두 같고 검진 결과 번호만 없다
    saved = FollowUpReportResponse.model_validate((await SentFollowUpReport.get()).report)
    assert data == saved.model_dump(mode="json", by_alias=True, exclude={"id"})
    assert (data["target"]["name"], data["hospitalSummary"]) == ("홍*동", "병원 소견")
    assert (_values(data), len(data["healthAges"])) == (["55"], 1)
    item = data["resultGroups"][0]["items"][0]
    assert (item["precaution"], item["targetGender"]) == ("8시간 금식", 3)
    assert await _logs() == [(checkup_result.id, "VIEW")]


async def test_get_report_shows_sent_values_until_correction_is_sent(
    client: AsyncClient,
    checkup_result: CheckupResult,
    follow_up_report_service: FollowUpReportService,
) -> None:
    token = _token(checkup_result.result_key)
    await CheckupResultDetail.filter(checkup_result_id=checkup_result.id).update(value="95")

    before = await _get_report(client, checkup_result.result_key, token)
    await follow_up_report_service.save_sent_report(checkup_result.id, _SENT_AT + timedelta(days=1))
    after = await _get_report(client, checkup_result.result_key, token)

    assert (_values(before.json()["data"]), _values(after.json()["data"])) == (["55"], ["95"])
    # 열 때마다 남긴다
    assert await _logs() == [(checkup_result.id, "VIEW")] * 2


async def test_get_report_saved_without_precaution_and_target_gender_opens(
    client: AsyncClient, checkup_result: CheckupResult
) -> None:
    # 두 칸이 생기기 전에 저장한 보고서
    sent_report = await SentFollowUpReport.get()
    for group in sent_report.report["result_groups"]:
        for item in group["items"]:
            del item["precaution"], item["target_gender"]
    await sent_report.save()

    response = await _get_report(
        client, checkup_result.result_key, _token(checkup_result.result_key)
    )

    assert response.status_code == 200, response.text
    item = response.json()["data"]["resultGroups"][0]["items"][0]
    assert (item["value"], item["precaution"], item["targetGender"]) == ("55", "", None)


def _no_token(_report_key: str) -> None:
    return None


def _expired_token(report_key: str) -> str:
    return _token(report_key, _expires_at(minutes=-1))


def _other_report_token(_report_key: str) -> str:
    return _token("3f2b8c1e-9a4d-4c7b-8e21-5d6f0a9b1c2d")


def _account_token(report_key: str) -> str:
    return encode_access_token(
        user_key=report_key,
        refresh_token_hash="9f2c" * 16,
        expires_at=_expires_at(),
        secret=TEST_JWT_SECRET,
    )


@pytest.mark.parametrize(
    "make_token", [_no_token, _expired_token, _other_report_token, _account_token]
)
async def test_get_report_without_verification_returns_401_without_record(
    client: AsyncClient, checkup_result: CheckupResult, make_token: Any
) -> None:
    response = await _get_report(
        client, checkup_result.result_key, make_token(checkup_result.result_key)
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "IDENTITY_VERIFICATION_REQUIRED"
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
