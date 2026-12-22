"""FollowUpReportService 단위 테스트 — repository·센터 service 를 mock 으로 바꿔 규칙만 본다."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from pytest_mock import MockerFixture

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.models import CheckupResult, CheckupResultDispatch
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    CheckupType,
    FollowUpReportDateType,
    FollowUpSendState,
    ReservationType,
    SendState,
    SummaryState,
)
from app.follow_up_reports.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
)
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.schemas import (
    FollowUpReportListFilter,
    FollowUpReportListItem,
    FollowUpReportListQuery,
    PreviewTokenResponse,
)
from app.follow_up_reports.service import FollowUpReportService, follow_up_send_state
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer
from app.lib.timezones import KST

_ADMIN = CurrentAccount(
    id=1,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="김관리",
    account_role=AccountRole.ADMIN,
    center_id=None,
    is_account_manager=False,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)
_HOSPITAL_USER = _ADMIN.model_copy(
    update={"id": 2, "name": "이담당", "account_role": AccountRole.USER, "center_id": 7}
)
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")
# 2026-12-01 0시 KST
_CHECKUP_DATE = datetime(2026, 11, 30, 15, tzinfo=UTC)


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(FollowUpReportRepository, instance=True)
    return mock


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.find_accessible_center_ids.return_value = None
    return mock


@pytest.fixture
def access_log_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccessLogService, instance=True)
    return mock


@pytest.fixture
def preview_token_issuer(mocker: MockerFixture) -> Mock:
    mock: Mock = mocker.create_autospec(PreviewTokenIssuer, instance=True)
    mock.issue.return_value = "preview-token"
    return mock


@pytest.fixture
def service(
    repository: AsyncMock,
    center_service: AsyncMock,
    access_log_service: AsyncMock,
    preview_token_issuer: Mock,
) -> FollowUpReportService:
    return FollowUpReportService(
        repository, center_service, access_log_service, preview_token_issuer
    )


def _list_query(**fields: Any) -> FollowUpReportListQuery:
    return FollowUpReportListQuery.model_validate(fields, by_name=True)


def _given_page(repository: AsyncMock, mocker: MockerFixture, *dispatches: Any) -> None:
    repository.find_dispatches_paged.return_value = mocker.Mock(
        items=list(dispatches), page=1, pages=1, size=50, total=len(dispatches)
    )
    repository.count_send_states.return_value = {FollowUpSendState.WAIT: len(dispatches)}


def _list_dispatch(
    mocker: MockerFixture,
    *,
    send_edited_at: datetime | None,
    account_name: str | None,
) -> CheckupResultDispatch:
    center = mocker.Mock(code="H00007", name_kor="강남센터")
    checkup_result = mocker.Mock(
        spec=CheckupResult,
        id=10,
        checkup_type=CheckupType.RECRUIT,
        center=center,
        target_name="홍길동",
        target_birthday=date(1980, 1, 2),
        target_gender=1,
        checkup_date=_CHECKUP_DATE,
    )
    account = None if account_name is None else mocker.Mock(spec=["name"])
    if account is not None:
        account.name = account_name
    dispatch: CheckupResultDispatch = mocker.Mock(
        spec=CheckupResultDispatch,
        checkup_result=checkup_result,
        account=account,
        resv_type=ReservationType.WALK_IN,
        is_third_party=True,
        summary_state=SummaryState.SUMMARY_CONFIRM,
        send_state=SendState.WAIT,
        send_date=date(2026, 12, 3),
        send_edited_at=send_edited_at,
        created_at=datetime(2026, 12, 2, tzinfo=UTC),
    )
    return dispatch


async def test_list_follow_up_reports_builds_filter_from_query_and_scope(
    service: FollowUpReportService,
    repository: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center_service.find_accessible_center_ids.return_value = [7, 8]
    _given_page(repository, mocker)
    query = _list_query(
        date_type=FollowUpReportDateType.DONE_AT,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 3),
        search="길동",
        send_state=FollowUpSendState.AVAILABLE,
        checkup_type=CheckupType.RECRUIT,
        resv_type=ReservationType.WALK_IN,
        center_codes=["H00007"],
    )

    await service.list_follow_up_reports(query, _HOSPITAL_USER, _CLIENT)

    center_service.find_accessible_center_ids.assert_awaited_once_with(_HOSPITAL_USER)
    expected = FollowUpReportListFilter(
        date_type=FollowUpReportDateType.DONE_AT,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 3),
        start_at=datetime(2026, 11, 30, 15, tzinfo=UTC),
        end_at=datetime(2026, 12, 3, 15, tzinfo=UTC),
        search="길동",
        checkup_type=CheckupType.RECRUIT,
        resv_type=ReservationType.WALK_IN,
        center_codes=["H00007"],
        center_ids=[7, 8],
    )
    repository.find_dispatches_paged.assert_awaited_once_with(
        expected, FollowUpSendState.AVAILABLE, query
    )
    repository.count_send_states.assert_awaited_once_with(expected)


async def test_list_follow_up_reports_without_period_uses_last_90_days_in_kst(
    service: FollowUpReportService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    _given_page(repository, mocker)
    today = datetime.now(KST).date()

    await service.list_follow_up_reports(_list_query(), _ADMIN, _CLIENT)

    list_filter: FollowUpReportListFilter = repository.find_dispatches_paged.await_args.args[0]
    assert list_filter.date_type == FollowUpReportDateType.CREATED
    assert list_filter.start_at == datetime.combine(
        today - timedelta(days=90), time.min, KST
    ).astimezone(UTC)
    assert list_filter.end_at == datetime.combine(
        today + timedelta(days=1), time.min, KST
    ).astimezone(UTC)
    assert list_filter.center_ids is None
    assert (list_filter.start_date, list_filter.end_date) == (today - timedelta(days=90), today)


async def test_list_follow_up_reports_only_end_date_starts_90_days_before(
    service: FollowUpReportService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    _given_page(repository, mocker)

    await service.list_follow_up_reports(_list_query(end_date=date(2026, 12, 31)), _ADMIN, _CLIENT)

    list_filter: FollowUpReportListFilter = repository.find_dispatches_paged.await_args.args[0]
    assert list_filter.start_at == datetime(2026, 10, 1, 15, tzinfo=UTC)


async def test_list_follow_up_reports_maps_items_and_fills_zero_counts(
    service: FollowUpReportService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    edited_at = datetime(2026, 12, 5, tzinfo=UTC)
    _given_page(
        repository,
        mocker,
        _list_dispatch(mocker, send_edited_at=edited_at, account_name="김관리"),
        _list_dispatch(mocker, send_edited_at=None, account_name=None),
    )

    response = await service.list_follow_up_reports(_list_query(), _ADMIN, _CLIENT)

    assert response.items[0] == FollowUpReportListItem(
        id=10,
        resv_type=ReservationType.WALK_IN,
        checkup_type=CheckupType.RECRUIT,
        center_code="H00007",
        center_name="강남센터",
        target_name="홍길동",
        target_birthday=date(1980, 1, 2),
        target_gender=1,
        checkup_date=date(2026, 12, 1),
        is_third_party=True,
        send_state=FollowUpSendState.WAIT,
        edited_at=edited_at,
        send_date=date(2026, 12, 3),
        account_name="김관리",
    )
    assert response.items[1].edited_at == datetime(2026, 12, 2, tzinfo=UTC)
    assert response.items[1].account_name is None
    assert response.send_state_counts == {
        FollowUpSendState.UNAVAILABLE: 0,
        FollowUpSendState.AVAILABLE: 0,
        FollowUpSendState.WAIT: 2,
        FollowUpSendState.SUCCESS: 0,
        FollowUpSendState.FAIL: 0,
        FollowUpSendState.CANCEL: 0,
    }
    assert response.page_data.total == 2


async def test_list_follow_up_reports_records_search_with_used_period(
    service: FollowUpReportService,
    repository: AsyncMock,
    access_log_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given_page(repository, mocker)
    query = _list_query(end_date=date(2026, 12, 31), search="길동", center_codes=["H00007"])

    await service.list_follow_up_reports(query, _HOSPITAL_USER, _CLIENT)

    access_log_service.record.assert_awaited_once_with(
        AccessEntry(
            action=AccessAction.SEARCH,
            account=_HOSPITAL_USER,
            detail={
                "page": 1,
                "size": 50,
                "dateType": "CREATED",
                "startDate": "2026-10-02",
                "endDate": "2026-12-31",
                "search": "길동",
                "sendState": None,
                "checkupType": None,
                "resvType": None,
                "centerCodes": ["H00007"],
            },
            ip_address="203.0.113.5",
            user_agent="Chrome/1",
        )
    )


@pytest.mark.parametrize(
    ("summary_state", "send_state", "expected"),
    [
        *[
            (state, None, FollowUpSendState.UNAVAILABLE)
            for state in SummaryState
            if state != SummaryState.SUMMARY_CONFIRM
        ],
        (SummaryState.SUMMARY_CONFIRM, None, FollowUpSendState.AVAILABLE),
        *[(SummaryState.REGISTERED, state, FollowUpSendState(state.value)) for state in SendState],
    ],
)
def test_follow_up_send_state_splits_unsent_by_confirm(
    mocker: MockerFixture,
    summary_state: SummaryState,
    send_state: SendState | None,
    expected: FollowUpSendState,
) -> None:
    dispatch = mocker.Mock(
        spec=CheckupResultDispatch, summary_state=summary_state, send_state=send_state
    )

    assert follow_up_send_state(dispatch) == expected


_RESULT_KEY = "3f2a9c1e-7b4d-4e21-9a0f-5c6d7e8f9a0b"


def _preview_dispatch(mocker: MockerFixture, center_id: int = 7) -> Mock:
    checkup_result = mocker.Mock(spec=CheckupResult, center_id=center_id, result_key=_RESULT_KEY)
    dispatch: Mock = mocker.Mock(spec=CheckupResultDispatch, checkup_result=checkup_result)
    return dispatch


@pytest.mark.parametrize(
    ("account", "user_type", "accessible_center_ids"),
    [(_ADMIN, "ADMIN", None), (_HOSPITAL_USER, "HOSPITAL", [7])],
    ids=["admin", "hospital"],
)
async def test_issue_preview_token_returns_token_and_result_key(
    service: FollowUpReportService,
    repository: AsyncMock,
    center_service: AsyncMock,
    preview_token_issuer: Mock,
    mocker: MockerFixture,
    account: CurrentAccount,
    user_type: str,
    accessible_center_ids: list[int] | None,
) -> None:
    repository.find_dispatch.return_value = _preview_dispatch(mocker)
    center_service.find_accessible_center_ids.return_value = accessible_center_ids

    response = await service.issue_preview_token(10, account)

    assert response == PreviewTokenResponse(token="preview-token", examinee_id=_RESULT_KEY)
    repository.find_dispatch.assert_awaited_once_with(10)
    # 토큰은 부른 계정으로 만든다
    preview_token_issuer.issue.assert_called_once_with(account.user_key, user_type)


async def test_issue_preview_token_unknown_result_returns_404(
    service: FollowUpReportService, repository: AsyncMock, preview_token_issuer: Mock
) -> None:
    repository.find_dispatch.return_value = None

    with pytest.raises(CheckupResultNotFoundError):
        await service.issue_preview_token(10, _ADMIN)

    preview_token_issuer.issue.assert_not_called()


async def test_issue_preview_token_other_center_returns_403(
    service: FollowUpReportService,
    repository: AsyncMock,
    center_service: AsyncMock,
    preview_token_issuer: Mock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch.return_value = _preview_dispatch(mocker, center_id=8)
    center_service.find_accessible_center_ids.return_value = [7]

    with pytest.raises(CheckupResultAccessDeniedError):
        await service.issue_preview_token(10, _HOSPITAL_USER)

    center_service.find_accessible_center_ids.assert_awaited_once_with(_HOSPITAL_USER)
    preview_token_issuer.issue.assert_not_called()


def test_issue_clinical_evidence_token_uses_caller(
    service: FollowUpReportService, preview_token_issuer: Mock
) -> None:
    response = service.issue_clinical_evidence_token(_HOSPITAL_USER)

    assert response.token == "preview-token"
    preview_token_issuer.issue.assert_called_once_with(_HOSPITAL_USER.user_key, "HOSPITAL")
