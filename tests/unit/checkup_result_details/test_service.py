"""CheckupResultDetailService 단위 테스트 — repository·다른 service 를 mock 으로 바꾼다."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_details.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
)
from app.checkup_result_details.repository import CheckupResultDetailRepository
from app.checkup_result_details.schemas import CheckupResultItem
from app.checkup_result_details.service import CheckupResultDetailService
from app.db.models import CheckupResultDetail, CheckupResultDispatch
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    CheckupType,
    FollowUpSendState,
    ReservationType,
    SummaryState,
)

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


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultDetailRepository, instance=True)
    mock.find_details.return_value = []
    mock.find_latest_summary.return_value = None
    mock.find_latest_hospital_summary.return_value = None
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
def service(
    repository: AsyncMock, center_service: AsyncMock, access_log_service: AsyncMock
) -> CheckupResultDetailService:
    return CheckupResultDetailService(repository, center_service, access_log_service)


def _dispatch(mocker: MockerFixture, *, center_id: int = 7) -> CheckupResultDispatch:
    checkup_result = mocker.Mock(
        id=10,
        center_id=center_id,
        center=mocker.Mock(code="H00007", name_kor="강남센터"),
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        checkup_type=CheckupType.TOTAL,
        checkup_date=datetime(2026, 11, 30, 15, tzinfo=UTC),
    )
    dispatch: CheckupResultDispatch = mocker.Mock(
        spec=CheckupResultDispatch,
        id=20,
        checkup_result=checkup_result,
        account=None,
        resv_type=ReservationType.WALK_IN,
        summary_state=SummaryState.REGISTERED,
        send_state=None,
        target_phone="01012345678",
        is_third_party=True,
        summary_edited_at=None,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    return dispatch


async def test_get_checkup_result_records_view_after_reading(
    service: CheckupResultDetailService,
    repository: AsyncMock,
    center_service: AsyncMock,
    access_log_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center_service.find_accessible_center_ids.return_value = [7]
    repository.find_dispatch.return_value = _dispatch(mocker)

    response = await service.get_checkup_result(10, _HOSPITAL_USER, _CLIENT)

    repository.find_details.assert_awaited_once_with(10)
    repository.find_latest_summary.assert_awaited_once_with(20)
    repository.find_latest_hospital_summary.assert_awaited_once_with(20)
    access_log_service.record.assert_awaited_once_with(
        AccessEntry(
            action=AccessAction.VIEW,
            account=_HOSPITAL_USER,
            checkup_result_id=10,
            ip_address="203.0.113.5",
            user_agent="Chrome/1",
        )
    )
    assert response.checkup.checkup_date == date(2026, 12, 1)
    assert response.edited_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert response.created_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert response.send_state == FollowUpSendState.UNAVAILABLE


async def test_get_checkup_result_unknown_raises_not_found_without_record(
    service: CheckupResultDetailService,
    repository: AsyncMock,
    access_log_service: AsyncMock,
) -> None:
    repository.find_dispatch.return_value = None

    with pytest.raises(CheckupResultNotFoundError):
        await service.get_checkup_result(10, _ADMIN, _CLIENT)

    access_log_service.record.assert_not_awaited()


async def test_get_checkup_result_out_of_scope_raises_403_without_record(
    service: CheckupResultDetailService,
    repository: AsyncMock,
    center_service: AsyncMock,
    access_log_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    center_service.find_accessible_center_ids.return_value = [8]
    repository.find_dispatch.return_value = _dispatch(mocker, center_id=7)

    with pytest.raises(CheckupResultAccessDeniedError):
        await service.get_checkup_result(10, _HOSPITAL_USER, _CLIENT)

    repository.find_details.assert_not_awaited()
    access_log_service.record.assert_not_awaited()


async def test_get_checkup_result_deleted_small_checkup_goes_to_empty_group(
    service: CheckupResultDetailService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    # 소분류가 지워져도(SET_NULL) 저장된 값은 보여 준다.
    repository.find_dispatch.return_value = _dispatch(mocker)
    detail: CheckupResultDetail = mocker.Mock(
        spec=CheckupResultDetail,
        small_checkup=None,
        small_checkup_criteria=None,
        value="55",
        unit="mg/dL",
        is_positive=None,
        is_warning=False,
    )
    repository.find_details.return_value = [detail]

    response = await service.get_checkup_result(10, _ADMIN, _CLIENT)

    group = response.result_groups[0]
    assert (group.large_checkup_code, group.large_checkup_name) == ("", "")
    assert (group.middle_checkup_code, group.middle_checkup_name) == ("", "")
    assert group.items == [
        CheckupResultItem(
            small_checkup_code="",
            name="",
            value="55",
            unit="mg/dL",
            is_positive=None,
            is_warning=False,
            male_min=None,
            male_max=None,
            female_min=None,
            female_max=None,
            basic_graph_type=None,
            detail_graph_type=None,
        )
    ]
