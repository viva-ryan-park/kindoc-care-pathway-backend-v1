"""EvaluationService 단위 테스트 — repository·센터 service 를 mock 으로 바꿔 규칙만 본다."""

from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.models import (
    CheckupCenter,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    Notification,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    EvaluationListDateType,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluations.exceptions import (
    EvaluationSendDateError,
    EvaluationSendMsgHubFailedError,
)
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import (
    EvaluationFilterQuery,
    EvaluationListFilter,
    EvaluationListQuery,
    EvaluationSendCount,
    EvaluationSendInfo,
    EvaluationSendScheduleRequest,
)
from app.evaluations.service import (
    EvaluationService,
    _log_months,
    derive_evaluation_state,
    find_send_attempt,
    oldest_send_date,
    summarize_send_schedules,
    write_evaluation_csv,
)
from app.integrations.msghub.client import MsgHubClient
from app.integrations.msghub.exceptions import MsgHubRequestError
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
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(EvaluationRepository, instance=True)
    mock.find_dispatches_paged.return_value = mocker.Mock(
        items=[], page=1, pages=0, size=50, total=0
    )
    mock.count_evaluation_states.return_value = {EvaluationState.AI_SUCCESS: 3}
    mock.find_judged_evaluations.return_value = []
    mock.find_send_schedules.return_value = []
    return mock


@pytest.fixture
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.find_accessible_center_ids.return_value = [7, 8]
    return mock


@pytest.fixture
def access_log_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AccessLogService, instance=True)
    return mock


@pytest.fixture
def msghub_client(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(MsgHubClient, instance=True)
    mock.enabled = True
    mock.delete_pending.return_value = 1
    return mock


@pytest.fixture
def service(
    mocker: MockerFixture,
    repository: AsyncMock,
    center_service: AsyncMock,
    access_log_service: AsyncMock,
    msghub_client: AsyncMock,
) -> EvaluationService:
    mocker.patch("app.evaluations.service.in_transaction", return_value=nullcontext())
    return EvaluationService(
        repository,
        center_service,
        access_log_service,
        msghub_client,
        environment="test",
        allows_same_day_send=False,
        adoc_web_url="https://adoc.test/",
    )


def _list_query(**fields: Any) -> EvaluationListQuery:
    return EvaluationListQuery.model_validate(fields, by_name=True)


def _schedule(
    small_checkup_id: int, status: EvaluationSendStatus, send_date: date = date(2026, 12, 24)
) -> CheckupResultEvaluationSendSchedule:
    return CheckupResultEvaluationSendSchedule(
        dispatch_id=1, small_checkup_id=small_checkup_id, send_date=send_date, status=status
    )


async def test_list_evaluations_builds_filter_from_query_and_scope(
    service: EvaluationService, repository: AsyncMock, center_service: AsyncMock
) -> None:
    query = _list_query(
        date_type=EvaluationListDateType.DONE_AT,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 3),
        search="길동",
        evaluation_state=EvaluationState.AI_CONFIRM,
        center_codes=["H00007"],
        small_checkup_codes=["CH10"],
    )

    response = await service.list_evaluations(query, _HOSPITAL_USER, _CLIENT)

    center_service.find_accessible_center_ids.assert_awaited_once_with(_HOSPITAL_USER)
    expected = EvaluationListFilter(
        date_type=EvaluationListDateType.DONE_AT,
        start_at=datetime(2026, 11, 30, 15, tzinfo=UTC),
        end_at=datetime(2026, 12, 3, 15, tzinfo=UTC),
        search="길동",
        center_codes=["H00007"],
        small_checkup_codes=["CH10"],
        center_ids=[7, 8],
    )
    # 유소견 상태는 목록에만 걸고 건수에는 걸지 않는다
    repository.find_dispatches_paged.assert_awaited_once_with(
        expected, EvaluationState.AI_CONFIRM, query
    )
    repository.count_evaluation_states.assert_awaited_once_with(expected)
    # 빠진 상태는 0 으로 채운다
    assert response.evaluation_state_counts == {
        **dict.fromkeys(EvaluationState, 0),
        EvaluationState.AI_SUCCESS: 3,
    }


async def test_list_evaluations_without_period_uses_last_90_days(
    service: EvaluationService, repository: AsyncMock
) -> None:
    today = datetime.now(KST).date()

    await service.list_evaluations(_list_query(), _HOSPITAL_USER, _CLIENT)

    list_filter = repository.find_dispatches_paged.await_args.args[0]
    start = datetime.combine(today - timedelta(days=90), time(), KST)
    end = datetime.combine(today + timedelta(days=1), time(), KST)
    assert (list_filter.start_at, list_filter.end_at) == (start, end)


async def test_list_evaluations_records_search_with_resolved_period(
    service: EvaluationService, access_log_service: AsyncMock
) -> None:
    today = datetime.now(KST).date()

    await service.list_evaluations(_list_query(search="길동"), _HOSPITAL_USER, _CLIENT)

    entry: AccessEntry = access_log_service.record.await_args.args[0]
    assert (entry.action, entry.account, entry.ip_address, entry.user_agent) == (
        AccessAction.SEARCH,
        _HOSPITAL_USER,
        "203.0.113.5",
        "Chrome/1",
    )
    assert entry.detail is not None
    assert (entry.detail["search"], entry.detail["startDate"], entry.detail["endDate"]) == (
        "길동",
        (today - timedelta(days=90)).isoformat(),
        today.isoformat(),
    )


def test_summarize_send_schedules_without_rows_counts_all_as_unset() -> None:
    summary = summarize_send_schedules([], evaluation_count=3)

    assert summary == EvaluationSendInfo(
        send_date=None,
        send_count=EvaluationSendCount(
            reserved=0, success=0, fail=0, fail_retry=0, cancel=0, unset=3
        ),
    )


def test_summarize_send_schedules_uses_latest_row_per_item() -> None:
    schedules = [
        _schedule(1, EvaluationSendStatus.RESERVED, date(2026, 12, 20)),
        _schedule(1, EvaluationSendStatus.CANCEL, date(2026, 12, 20)),
        _schedule(2, EvaluationSendStatus.FAIL),
        _schedule(3, EvaluationSendStatus.RESERVED, date(2026, 12, 26)),
        _schedule(4, EvaluationSendStatus.RESERVED, date(2026, 12, 25)),
        _schedule(5, EvaluationSendStatus.FAIL_RETRY, date(2026, 12, 19)),
    ]

    summary = summarize_send_schedules(schedules, evaluation_count=6)

    # 취소된 20일은 발송예정일이 아니다. 예약 중인 25·26일 가운데 이른 날
    assert summary == EvaluationSendInfo(
        send_date=date(2026, 12, 25),
        send_count=EvaluationSendCount(
            reserved=2, success=0, fail=1, fail_retry=1, cancel=1, unset=1
        ),
    )


def test_summarize_send_schedules_unset_is_never_negative() -> None:
    # 재판정으로 판정 항목이 줄어 예약 줄 항목이 더 많아도 미지정은 0 이다
    schedules = [
        _schedule(1, EvaluationSendStatus.SUCCESS),
        _schedule(2, EvaluationSendStatus.SUCCESS),
    ]

    summary = summarize_send_schedules(schedules, evaluation_count=1)

    assert summary.send_count == EvaluationSendCount(
        reserved=0, success=2, fail=0, fail_retry=0, cancel=0, unset=0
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


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (13, 59, False),
        (14, 0, True),
        (14, 9, True),
        # 같은 시각에 두 바퀴 넣지 않는다
        (14, 10, False),
        (15, 0, True),
        (16, 9, True),
        (16, 10, False),
        (17, 0, False),
    ],
)
def test_find_send_attempt_opens_three_times_a_day(hour: int, minute: int, expected: bool) -> None:
    now = datetime(2026, 12, 24, hour, minute, tzinfo=KST).astimezone(UTC)

    attempt = find_send_attempt(now, time(14, 0))

    assert attempt == (datetime(2026, 12, 24, hour, tzinfo=KST) if expected else None)


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (0, 0, date(2026, 12, 22)),
        # 3일째 16시에 넣는 바퀴까지는 기한 안이다
        (16, 9, date(2026, 12, 22)),
        (16, 10, date(2026, 12, 23)),
        (23, 59, date(2026, 12, 23)),
    ],
)
def test_oldest_send_date_closes_after_last_attempt(hour: int, minute: int, expected: date) -> None:
    now = datetime(2026, 12, 24, hour, minute, tzinfo=KST).astimezone(UTC)

    assert oldest_send_date(now, time(14, 0)) == expected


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


def test_write_evaluation_csv_writes_bom_and_skips_duplicate_columns() -> None:
    # 판정 그룹 이름이 "기타" 여도 칸은 하나다
    content = write_evaluation_csv([{"이름": "홍길동", "기타": "a\nb"}], ["이름", "기타", "기타"])

    assert content == '\ufeff이름,기타\r\n홍길동,"a\nb"\r\n'.encode()


async def test_download_evaluations_without_state_asks_four_states(
    service: EvaluationService, repository: AsyncMock, access_log_service: AsyncMock
) -> None:
    repository.find_dispatches_for_download.return_value = []
    repository.find_evaluation_groups.return_value = ["당뇨"]

    csv_file = await service.download_evaluations(
        EvaluationFilterQuery.model_validate({}, by_name=True), _HOSPITAL_USER, _CLIENT
    )

    states = repository.find_dispatches_for_download.await_args.args[1]
    assert states == [
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_CONFIRM,
        EvaluationState.SENDING,
        EvaluationState.ALL_SENT,
    ]
    repository.find_judged_evaluations.assert_not_awaited()
    assert csv_file.content.decode("utf-8-sig").splitlines() == [
        "예약방식,검진타입,병원명,이름,생년월일,성별,연락처,검진완료일,정보제공동의,상태,당뇨,기타"
    ]
    entry: AccessEntry = access_log_service.record.await_args.args[0]
    assert (entry.action, entry.detail["rowCount"] if entry.detail else None) == (
        AccessAction.DOWNLOAD,
        0,
    )


def _given_reservable(
    mocker: MockerFixture, repository: AsyncMock, *, previous: bool = False
) -> None:
    """예약할 수 있는 결과 하나. previous 면 예약 중인 옛 줄(번호 5)이 있다."""
    center = mocker.Mock(spec=CheckupCenter, code="H00007", name_kor="KMI 강남", tel="0212345678")
    checkup_result = mocker.Mock(
        spec=CheckupResult,
        center=center,
        center_id=7,
        target_name="홍길동",
        checkup_date=datetime(2026, 12, 1, tzinfo=UTC),
    )
    repository.find_dispatch_for_update.return_value = mocker.Mock(
        spec=CheckupResultDispatch,
        id=1,
        checkup_result=checkup_result,
        evaluation_state=EvaluationState.AI_CONFIRM,
        target_phone="01012345678",
        is_third_party=True,
    )
    small_checkup = mocker.Mock(spec=SmallCheckup)
    # Mock 의 name 인자는 Mock 자신의 이름이라 따로 넣는다
    small_checkup.name = "공복혈당"
    repository.find_judged_evaluation.return_value = mocker.Mock(
        spec=CheckupResultEvaluation, id=1, small_checkup_id=3, small_checkup=small_checkup
    )
    repository.get_latest_send_schedule.return_value = (
        CheckupResultEvaluationSendSchedule(
            id=5, send_date=date(2026, 12, 30), status=EvaluationSendStatus.RESERVED
        )
        if previous
        else None
    )
    repository.create_send_schedule.return_value = CheckupResultEvaluationSendSchedule(
        id=6, send_date=date(2026, 12, 31), status=EvaluationSendStatus.RESERVED
    )
    repository.find_notification.return_value = Notification(template_code="EVAL_SEND")


def _request() -> EvaluationSendScheduleRequest:
    return EvaluationSendScheduleRequest.model_validate(
        {"send_date": datetime.now(KST).date() + timedelta(days=3)}, by_name=True
    )


async def test_set_send_schedule_register_error_returns_502(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    _given_reservable(mocker, repository)
    msghub_client.register.side_effect = MsgHubRequestError("register")

    with pytest.raises(EvaluationSendMsgHubFailedError):
        await service.set_send_schedule(10, 1, _request(), _HOSPITAL_USER)

    msghub_client.delete_pending.assert_not_awaited()


async def test_set_send_schedule_delete_error_undoes_new_row(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    # 옛 줄을 지우지 못하면 방금 넣은 새 줄을 지워 둘이 함께 나가지 않게 한다
    _given_reservable(mocker, repository, previous=True)
    msghub_client.delete_pending.side_effect = [MsgHubRequestError("delete"), 1]

    with pytest.raises(EvaluationSendMsgHubFailedError):
        await service.set_send_schedule(10, 1, _request(), _HOSPITAL_USER)

    assert [call.args[0] for call in msghub_client.delete_pending.await_args_list] == [
        ["evs-test-5"],
        ["evs-test-6"],
    ]


async def test_set_send_schedule_undo_error_keeps_original_error(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    _given_reservable(mocker, repository, previous=True)
    msghub_client.delete_pending.side_effect = MsgHubRequestError("delete")

    with pytest.raises(EvaluationSendMsgHubFailedError):
        await service.set_send_schedule(10, 1, _request(), _HOSPITAL_USER)

    assert msghub_client.delete_pending.await_count == 2


async def test_set_send_schedule_template_without_code_returns_502(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    _given_reservable(mocker, repository)
    repository.find_notification.return_value = Notification(template_code="")

    with pytest.raises(EvaluationSendMsgHubFailedError):
        await service.set_send_schedule(10, 1, _request(), _HOSPITAL_USER)

    msghub_client.register.assert_not_awaited()


async def test_set_send_schedule_disabled_msghub_skips_alimtalk(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    # 로컬처럼 접속 정보가 없으면 예약만 한다
    _given_reservable(mocker, repository, previous=True)
    msghub_client.enabled = False

    await service.set_send_schedule(10, 1, _request(), _HOSPITAL_USER)

    repository.find_notification.assert_not_awaited()
    msghub_client.register.assert_not_awaited()


async def test_cancel_send_schedule_delete_error_returns_502(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    _given_reservable(mocker, repository, previous=True)
    msghub_client.delete_pending.side_effect = MsgHubRequestError("delete")

    with pytest.raises(EvaluationSendMsgHubFailedError):
        await service.cancel_send_schedule(10, 1, _HOSPITAL_USER)


async def test_sync_send_results_msghub_read_error_keeps_reserved(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    # 메시지허브를 읽지 못하면 예약을 그대로 두고 목록·상세는 그대로 보여 준다
    dispatch = mocker.Mock(
        spec=CheckupResultDispatch,
        id=1,
        is_third_party=True,
        evaluation_state=EvaluationState.SENDING,
    )
    repository.find_reserved_send_schedules.return_value = [
        CheckupResultEvaluationSendSchedule(id=5, dispatch_id=1, send_date=date(2026, 1, 1))
    ]
    msghub_client.find_results.side_effect = MsgHubRequestError("find_results")

    changed = await service._sync_send_results([dispatch])

    assert changed is False
    repository.finish_send_schedule.assert_not_awaited()


async def test_sync_send_results_disabled_msghub_skips(
    mocker: MockerFixture,
    service: EvaluationService,
    repository: AsyncMock,
    msghub_client: AsyncMock,
) -> None:
    # 로컬처럼 접속 정보가 없으면 결과를 맞추지 않는다
    msghub_client.enabled = False

    changed = await service._sync_send_results([mocker.Mock(spec=CheckupResultDispatch, id=1)])

    assert changed is False
    repository.find_reserved_send_schedules.assert_not_awaited()


def test_log_months_includes_previous_and_next_month() -> None:
    # 결과가 다음 달 로그 테이블로 갈 수 있어 앞뒤 달을 함께 본다 (해 바뀜 포함)
    assert _log_months([date(2026, 12, 31), date(2026, 12, 1)]) == [
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2027, 1, 1),
    ]
