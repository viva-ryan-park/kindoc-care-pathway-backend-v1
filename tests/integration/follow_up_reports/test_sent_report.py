"""발송한 보고서 저장 통합 테스트 — 발송 코드가 부를 service 함수를 실제 DB 로 본다."""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from httpx import AsyncClient
from tortoise.transactions import in_transaction

from app.access_logs.service import AccessLogService
from app.checkup_centers.service import CheckupCenterService
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultHealthAge,
    CheckupResultSummary,
    SentFollowUpReport,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import SummaryKind
from app.enums.health_ages import HealthAgeOrgan
from app.follow_up_reports.exceptions import CheckupResultNotFoundError
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.schemas import FollowUpReportResponse
from app.follow_up_reports.service import FollowUpReportService
from app.health_ages.repository import HealthAgeRepository
from app.health_ages.service import HealthAgeService
from app.integrations.innerpink.health_ages import HealthAgeClient
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_results import (
    create_checkup_result,
    create_checkup_result_detail,
    create_checkup_result_dispatch,
)
from tests.logins import post_login

_SENT_AT = datetime(2026, 12, 24, 1, 0, tzinfo=UTC)


@pytest.fixture
def health_age_requests() -> list[httpx.Request]:
    return []


@pytest.fixture
def service(health_age_requests: list[httpx.Request]) -> FollowUpReportService:
    def handle(request: httpx.Request) -> httpx.Response:
        health_age_requests.append(request)
        return httpx.Response(503)

    client = HealthAgeClient(
        base_url="http://innerpink-result.invalid",
        api_key="integration-test-only-innerpink-key",  # pragma: allowlist secret
        connect_timeout_seconds=1,
        read_timeout_seconds=1,
        transport=httpx.MockTransport(handle),
    )
    return FollowUpReportService(
        FollowUpReportRepository(),
        AsyncMock(spec=CheckupCenterService),
        AsyncMock(spec=AccessLogService),
        Mock(spec=PreviewTokenIssuer),
        HealthAgeService(HealthAgeRepository(), client),
    )


@pytest.fixture
async def checkup_result() -> CheckupResult:
    """검사값 55, 병원 소견, 간 건강나이가 있는 결과."""
    checkup_result = await create_checkup_result()
    dispatch = await create_checkup_result_dispatch(checkup_result=checkup_result)
    await create_checkup_result_detail(checkup_result=checkup_result)
    await CheckupResultSummary.create(
        dispatch=dispatch, summary="병원 소견", status=SummaryKind.HUMAN_PRIMARY
    )
    await CheckupResultHealthAge.create(
        checkup_result=checkup_result, organ=HealthAgeOrgan.HEPATO, health_age=50.1, peer_rank=37
    )
    return checkup_result


def _values(sent_report: SentFollowUpReport) -> list[str]:
    report = FollowUpReportResponse.model_validate(sent_report.report)
    return [item.value for group in report.result_groups for item in group.items]


async def test_save_sent_report_keeps_same_content_as_report_api(
    client: AsyncClient, service: FollowUpReportService, checkup_result: CheckupResult
) -> None:
    account = await create_account(
        account_role=AccountRole.USER, center_id=checkup_result.center_id
    )
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    response = await client.get(
        f"/api/v1/follow-up-reports/{checkup_result.id}",
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )

    await service.save_sent_report(checkup_result.id, _SENT_AT)

    [saved] = await SentFollowUpReport.all()
    assert (saved.checkup_result_id, saved.sent_at) == (checkup_result.id, _SENT_AT)
    report = FollowUpReportResponse.model_validate(saved.report)
    assert report.model_dump(mode="json", by_alias=True) == response.json()["data"]
    assert [age.organ for age in report.health_ages] == [HealthAgeOrgan.HEPATO]
    assert (report.hospital_summary, _values(saved)) == ("병원 소견", ["55"])


async def test_save_sent_report_has_no_identity(
    service: FollowUpReportService, checkup_result: CheckupResult
) -> None:
    await service.save_sent_report(checkup_result.id, _SENT_AT)

    text = json.dumps((await SentFollowUpReport.get()).report, ensure_ascii=False)
    assert "홍*동" in text
    for identity in ("홍길동", "1980-01-02", "01012345678", checkup_result.result_key):
        assert identity not in text


async def test_save_sent_report_adds_row_and_keeps_earlier_one(
    service: FollowUpReportService, checkup_result: CheckupResult
) -> None:
    await service.save_sent_report(checkup_result.id, _SENT_AT)
    first_report = (await SentFollowUpReport.get()).report
    # 보낸 뒤 검사값과 검사 항목 이름을 고치고 정정 발송한다
    await CheckupResultDetail.filter(checkup_result_id=checkup_result.id).update(value="95")
    await SmallCheckup.all().update(name="바뀐 이름")

    await service.save_sent_report(checkup_result.id, datetime(2026, 12, 25, 1, 0, tzinfo=UTC))

    first, second = await SentFollowUpReport.all().order_by("id")
    assert first.report == first_report
    assert (_values(first), _values(second)) == (["55"], ["95"])


async def test_save_sent_report_does_not_call_ai_server(
    service: FollowUpReportService,
    checkup_result: CheckupResult,
    health_age_requests: list[httpx.Request],
) -> None:
    # 간만 있고 나머지 부위는 비어 있다
    await service.save_sent_report(checkup_result.id, _SENT_AT)

    assert health_age_requests == []


async def test_save_sent_report_is_rolled_back_with_send_success(
    service: FollowUpReportService, checkup_result: CheckupResult
) -> None:
    async def fail_after_save() -> None:
        async with in_transaction(DEFAULT_CONNECTION):
            await service.save_sent_report(checkup_result.id, _SENT_AT)
            raise RuntimeError("발송 상태를 바꾸지 못했다")

    with pytest.raises(RuntimeError):
        await fail_after_save()

    assert await SentFollowUpReport.all().count() == 0


async def test_save_sent_report_waits_for_update_in_progress(
    service: FollowUpReportService, checkup_result: CheckupResult
) -> None:
    is_locked = asyncio.Event()

    async def save() -> None:
        await is_locked.wait()
        await service.save_sent_report(checkup_result.id, _SENT_AT)

    # 수정 트랜잭션과 연결을 나눠 쓰지 않게 먼저 만든다
    saving = asyncio.create_task(save())
    async with in_transaction(DEFAULT_CONNECTION):
        await CheckupResultDispatch.select_for_update().get(checkup_result_id=checkup_result.id)
        is_locked.set()
        await asyncio.sleep(0.3)
        assert not saving.done()
        await CheckupResultDetail.filter(checkup_result_id=checkup_result.id).update(value="95")
    await saving

    assert _values(await SentFollowUpReport.get()) == ["95"]


async def test_save_sent_report_unknown_result_raises(service: FollowUpReportService) -> None:
    with pytest.raises(CheckupResultNotFoundError):
        await service.save_sent_report(999999, _SENT_AT)

    assert await SentFollowUpReport.all().count() == 0
