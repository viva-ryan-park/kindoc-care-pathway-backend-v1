"""EvaluationService 단위 테스트 — repository·센터 service 를 mock 으로 바꿔 규칙만 본다."""

from contextlib import nullcontext
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.models import (
    CheckupResultEvaluationSendSchedule,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluations.exceptions import EvaluationSendDateError
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import (
    EvaluationSendScheduleRequest,
)
from app.evaluations.service import (
    EvaluationService,
    alimtalk_client_key,
    derive_evaluation_state,
)
from app.lib.timezones import KST

_HOSPITAL_USER = CurrentAccount(
    id=2,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="이담당",
    account_role=AccountRole.USER,
    center_id=7,
    is_account_manager=False,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(EvaluationRepository, instance=True)
    mock.find_judged_evaluations.return_value = []
    mock.find_send_schedules.return_value = []
    return mock


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.find_accessible_center_ids.return_value = [7, 8]
    return mock


@pytest.fixture
def service(
    mocker: MockerFixture,
    repository: AsyncMock,
    center_service: AsyncMock,
) -> EvaluationService:
    mocker.patch("app.evaluations.service.in_transaction", return_value=nullcontext())
    return EvaluationService(
        repository,
        center_service,
        allows_same_day_send=False,
    )


def _schedule(
    small_checkup_id: int, status: EvaluationSendStatus, send_date: date = date(2026, 12, 24)
) -> CheckupResultEvaluationSendSchedule:
    return CheckupResultEvaluationSendSchedule(
        dispatch_id=1, small_checkup_id=small_checkup_id, send_date=send_date, status=status
    )


def _latest(
    *rows: tuple[int, EvaluationSendStatus],
) -> dict[int, CheckupResultEvaluationSendSchedule]:
    return {
        small_checkup_id: _schedule(small_checkup_id, status) for small_checkup_id, status in rows
    }


def test_derive_evaluation_state_without_schedules_is_confirm() -> None:
    assert derive_evaluation_state({}) == EvaluationState.AI_CONFIRM


def test_derive_evaluation_state_all_scheduled_success_is_all_sent() -> None:
    latest = _latest((1, EvaluationSendStatus.SUCCESS), (2, EvaluationSendStatus.SUCCESS))

    assert derive_evaluation_state(latest) == EvaluationState.ALL_SENT


@pytest.mark.parametrize(
    "latest",
    [
        _latest((1, EvaluationSendStatus.SUCCESS), (2, EvaluationSendStatus.FAIL)),
        _latest((1, EvaluationSendStatus.SUCCESS), (2, EvaluationSendStatus.FAIL_RETRY)),
        _latest((1, EvaluationSendStatus.CANCEL), (2, EvaluationSendStatus.CANCEL)),
        _latest((1, EvaluationSendStatus.RESERVED), (2, EvaluationSendStatus.SUCCESS)),
    ],
)
def test_derive_evaluation_state_otherwise_is_sending(
    latest: dict[int, CheckupResultEvaluationSendSchedule],
) -> None:
    assert derive_evaluation_state(latest) == EvaluationState.SENDING


async def test_set_send_schedule_in_prod_rejects_today(
    service: EvaluationService, repository: AsyncMock
) -> None:
    # 운영(당일 지정 안 됨)은 내일부터다
    today = datetime.now(KST).date()
    request = EvaluationSendScheduleRequest.model_validate({"send_date": today}, by_name=True)

    with pytest.raises(EvaluationSendDateError) as raised:
        await service.set_send_schedule(10, 1, request, _HOSPITAL_USER)

    assert raised.value.details == [{"earliestSendDate": (today + timedelta(days=1)).isoformat()}]
    repository.find_dispatch_for_update.assert_not_awaited()


def test_alimtalk_client_key_with_largest_number_fits_msghub_column() -> None:
    # 가장 긴 환경 이름과 id 칸(BIGINT)의 가장 큰 값. UMS_MSG.CLIENT_KEY 는 40자까지다
    client_key = alimtalk_client_key("local", 2**63 - 1)

    assert client_key == "pw1-evs-local-9223372036854775807"  # pragma: allowlist secret
    assert len(client_key) <= 40
