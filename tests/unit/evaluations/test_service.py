"""유소견 발송 규칙 단위 테스트 — repository·다른 service 를 mock 으로 바꿔 규칙만 본다."""

from datetime import UTC, date, datetime

import pytest
from pytest_mock import MockerFixture

from app.db.models import (
    CheckupResultEvaluationSendSchedule,
)
from app.enums.checkup_results import (
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluation_followups.service import EvaluationFollowupService
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.exceptions import EvaluationSendDateError
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import (
    EvaluationSendScheduleData,
)
from app.evaluations.service import (
    EvaluationReservationService,
    EvaluationScheduleService,
    alimtalk_client_key,
    derive_evaluation_state,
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
        _latest((1, EvaluationSendStatus.CANCEL), (2, EvaluationSendStatus.CANCEL)),
        _latest((1, EvaluationSendStatus.RESERVED), (2, EvaluationSendStatus.SUCCESS)),
    ],
)
def test_derive_evaluation_state_otherwise_is_sending(
    latest: dict[int, CheckupResultEvaluationSendSchedule],
) -> None:
    assert derive_evaluation_state(latest) == EvaluationState.SENDING


async def test_schedule_sends_in_prod_rejects_today(mocker: MockerFixture) -> None:
    # 운영(당일 지정 안 됨)은 내일부터다
    repository = mocker.create_autospec(EvaluationRepository, instance=True)
    service = EvaluationScheduleService(
        repository,
        mocker.create_autospec(EvaluationStateService, instance=True),
        mocker.create_autospec(EvaluationFollowupService, instance=True),
        allows_same_day_send=False,
    )
    item = EvaluationSendScheduleData(
        evaluation_id=1,
        current_send_status=EvaluationItemSendStatus.NONE,
        current_level=EvaluationLevel.LOW,
        current_active_schedule_id=None,
        current_followup_updated_at=datetime(2026, 12, 29, tzinfo=UTC),
        send_date=date(2026, 12, 30),
        cycle_months=None,
    )

    with pytest.raises(EvaluationSendDateError) as raised:
        await service.schedule_sends(
            10, [item], account_id=2, accessible_center_ids=None, today=date(2026, 12, 30)
        )

    assert raised.value.details == [{"evaluationId": 1, "earliestSendDate": "2026-12-31"}]
    repository.find_dispatch_for_update.assert_not_awaited()


def test_alimtalk_client_key_with_largest_number_fits_msghub_column() -> None:
    # 가장 긴 환경 이름과 id 칸(BIGINT)의 가장 큰 값. UMS_MSG.CLIENT_KEY 는 40자까지다
    client_key = alimtalk_client_key("local", 2**63 - 1)

    assert client_key == "pw1-evs-local-9223372036854775807"  # pragma: allowlist secret
    assert len(client_key) <= 40


async def test_find_cancellable_schedule_ids_reads_only_reserved(mocker: MockerFixture) -> None:
    repository = mocker.create_autospec(EvaluationRepository, instance=True)
    schedules = [_schedule(index, status) for index, status in enumerate(EvaluationSendStatus)]
    for index, schedule in enumerate(schedules):
        schedule.id = index + 1
    repository.find_send_schedules.return_value = schedules
    service = EvaluationReservationService(
        repository, mocker.create_autospec(EvaluationStateService, instance=True)
    )

    reserved = [row.id for row in schedules if row.status == EvaluationSendStatus.RESERVED]
    assert await service.find_cancellable_schedule_ids(1) == reserved
