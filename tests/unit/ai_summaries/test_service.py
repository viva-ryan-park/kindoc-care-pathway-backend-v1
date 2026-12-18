import hashlib
import hmac
import re
from contextlib import nullcontext
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from pytest_mock import MockerFixture

from app.ai_summaries.exceptions import AiSummaryNotRequestedError, AiSummaryResultNotFoundError
from app.ai_summaries.repository import AiSummaryRepository
from app.ai_summaries.schemas import AiSummaryCallbackResponse, AiSummaryRequestData
from app.ai_summaries.service import AiSummaryService
from app.db.models import (
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    LargeCheckup,
    MiddleCheckup,
    SmallCheckup,
    SmallCheckupCriteria,
)
from app.enums.checkup_results import CheckupType, SummaryKind, SummaryState
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueCheckupDetail, QueueRequest

_SECRET = "unit-test-only-ai-user-key-secret-" + "0" * 40  # pragma: allowlist secret
_RESULT_KEY = "6f1c7f0e-2b7a-4d4e-9a51-0d2b6f3c8e11"
# 기존 형식 {종류}_{KST 날짜}_{uuid4 hex}
_TRANSACTION_ID = re.compile(r"^(enq|renq)_\d{8}_[0-9a-f]{32}$")


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AiSummaryRepository, instance=True)
    return mock


@pytest.fixture
def innerpink_client(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(InnerpinkClient, instance=True)
    return mock


@pytest.fixture(autouse=True)
def _no_transaction(mocker: MockerFixture) -> None:
    # 단위 테스트에는 DB 연결이 없다. 트랜잭션은 통합 테스트에서 본다.
    mocker.patch("app.ai_summaries.service.in_transaction", return_value=nullcontext())


@pytest.fixture
def service(repository: AsyncMock, innerpink_client: AsyncMock) -> AiSummaryService:
    return AiSummaryService(repository, innerpink_client, _SECRET)


def _dispatch(
    mocker: MockerFixture,
    checkup_type: CheckupType = CheckupType.TOTAL,
    **fields: Any,
) -> Mock:
    center = mocker.Mock(spec=CheckupCenter, name_kor="강남센터", code="H00007")
    values: dict[str, Any] = {
        "result_key": _RESULT_KEY,
        "target_name": "홍길동",
        "target_gender": 1,
        "target_birthday": date(1980, 1, 2),
        "center": center,
        "checkup_type": checkup_type,
        # 2026-12-01 0시 KST
        "checkup_date": datetime(2026, 11, 30, 15, tzinfo=UTC),
    }
    values.update(fields)
    checkup_result = mocker.Mock(spec=CheckupResult, **values)
    dispatch: Mock = mocker.Mock(
        spec=CheckupResultDispatch,
        id=20,
        checkup_result=checkup_result,
        target_phone="01012345678",
        summary_state=SummaryState.REGISTERED,
    )
    return dispatch


def _named(mock: Mock, name: str) -> Mock:
    # Mock(name=...) 은 mock 의 이름이라 모델의 name 칸은 따로 넣는다
    mock.configure_mock(name=name)
    return mock


def _detail(mocker: MockerFixture) -> Mock:
    small_checkup = mocker.Mock(
        spec=SmallCheckup,
        code="CH131",
        large_checkup=_named(mocker.Mock(spec=LargeCheckup, code="L01"), "혈액"),
        middle_checkup=_named(mocker.Mock(spec=MiddleCheckup, code="M01"), "지질"),
    )
    small_checkup.configure_mock(name="HDL 콜레스테롤")
    criteria = mocker.Mock(
        spec=SmallCheckupCriteria,
        male_min=40.0,
        male_max=None,
        female_min=50.0,
        female_max=None,
        basic_graph_type=1,
        detail_graph_type=None,
    )
    detail: Mock = mocker.Mock(
        spec=CheckupResultDetail,
        small_checkup=small_checkup,
        small_checkup_criteria=criteria,
        value="35",
        unit="mg/dL",
        is_positive=None,
        is_warning=True,
    )
    return detail


def _given(repository: AsyncMock, dispatch: Mock, details: list[Mock] | None = None) -> None:
    repository.find_dispatch.return_value = dispatch
    repository.find_details.return_value = details or []
    repository.get_dispatch_for_update.return_value = dispatch


def _sent(innerpink_client_method: AsyncMock) -> QueueRequest:
    assert innerpink_client_method.await_args is not None
    request: QueueRequest = innerpink_client_method.await_args.args[0]
    return request


async def test_request_summary_create_enqueues_and_sets_processing(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker), [_detail(mocker)])
    started_at = datetime.now(UTC)

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=False)
    )

    assert state == SummaryState.AI_SUMMARY_PROCESSING
    innerpink_client.re_enqueue.assert_not_awaited()
    sent = _sent(innerpink_client.enqueue)
    assert sent.transaction_id.startswith("enq_")
    assert _TRANSACTION_ID.match(sent.transaction_id)
    repository.get_dispatch_for_update.assert_awaited_once_with(20)
    kwargs = repository.update_ai_requested.await_args.kwargs
    assert repository.update_ai_requested.await_args.args == (20,)
    assert kwargs["summary_state"] == SummaryState.AI_SUMMARY_PROCESSING
    assert kwargs["transaction_id"] == sent.transaction_id
    assert started_at <= kwargs["requested_at"] <= datetime.now(UTC)
    # 시스템이 바꾼 상태라 변경자가 없다
    repository.create_summary_state_log.assert_awaited_once_with(
        20, SummaryState.AI_SUMMARY_PROCESSING, None
    )


async def test_request_summary_builds_body_like_legacy(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker), [_detail(mocker)])

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    sent = _sent(innerpink_client.enqueue)
    expected_digest = hmac.new(
        _SECRET.encode(), "홍길동|1|1980-01-02|01012345678".encode(), hashlib.sha256
    ).hexdigest()
    assert sent == QueueRequest(
        examinee_id=_RESULT_KEY,
        transaction_id=sent.transaction_id,
        user_key="WALKIN#" + expected_digest,
        name="홍길동",
        birthday=date(1980, 1, 2),
        gender=1,
        center_name="강남센터",
        center_code="H00007",
        # 검진일은 KST 날짜다
        checkup_date=date(2026, 12, 1),
        checkup_type="일반",
        checkup_details=[
            QueueCheckupDetail(
                small_checkup_code="CH131",
                small_checkup_name="HDL 콜레스테롤",
                middle_checkup_code="M01",
                middle_checkup_name="지질",
                large_checkup_code="L01",
                large_checkup_name="혈액",
                value="35",
                unit="mg/dL",
                is_positive=None,
                male_min=40.0,
                male_max=None,
                female_min=50.0,
                female_max=None,
                basic_graph_type=1,
                detail_graph_type=None,
                is_warning=True,
            )
        ],
    )


async def test_request_summary_detail_without_item_and_criteria_sends_blanks(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    detail = _detail(mocker)
    detail.small_checkup = None
    detail.small_checkup_criteria = None
    _given(repository, _dispatch(mocker), [detail])

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    [sent_detail] = _sent(innerpink_client.enqueue).checkup_details
    assert (sent_detail.small_checkup_code, sent_detail.large_checkup_code) == ("", "")
    assert (sent_detail.male_min, sent_detail.basic_graph_type) == (None, None)


@pytest.mark.parametrize(
    ("checkup_type", "name"),
    [
        (CheckupType.TOTAL, "일반"),
        (CheckupType.RECRUIT, "채용"),
        (CheckupType.ADDITIONAL, "추가"),
        (CheckupType.OPHTHALMOLOGY, "안과"),
        (CheckupType.NATIONAL, "국가"),
        (CheckupType.SPECIAL, "특수"),
    ],
)
async def test_request_summary_sends_legacy_checkup_type_name(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
    checkup_type: CheckupType,
    name: str,
) -> None:
    _given(repository, _dispatch(mocker, checkup_type))

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    assert _sent(innerpink_client.enqueue).checkup_type == name


async def test_request_summary_user_key_changes_with_person(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker))
    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))
    first = _sent(innerpink_client.enqueue).user_key
    _given(repository, _dispatch(mocker))
    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))
    same = _sent(innerpink_client.enqueue).user_key
    _given(repository, _dispatch(mocker, target_name="김철수"))

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    assert first == same
    assert _sent(innerpink_client.enqueue).user_key != first


async def test_request_summary_enqueue_failure_sets_fail(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker))
    innerpink_client.enqueue.side_effect = InnerpinkRequestError("enqueue", 500)

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=False)
    )

    # 보내지 못해도 예외를 올리지 않는다. 요청 번호는 남겨 둔다
    assert state == SummaryState.AI_SUMMARY_FAIL
    assert repository.update_ai_requested.await_args.kwargs["summary_state"] == (
        SummaryState.AI_SUMMARY_FAIL
    )
    repository.create_summary_state_log.assert_awaited_once_with(
        20, SummaryState.AI_SUMMARY_FAIL, None
    )


async def test_request_summary_update_re_enqueues(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker))

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=True)
    )

    assert state == SummaryState.AI_SUMMARY_PROCESSING
    innerpink_client.enqueue.assert_not_awaited()
    sent = _sent(innerpink_client.re_enqueue)
    assert _TRANSACTION_ID.match(sent.transaction_id)
    assert sent.transaction_id.startswith("renq_")


async def test_request_summary_update_not_in_ai_server_enqueues(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker))
    innerpink_client.re_enqueue.side_effect = InnerpinkNotFoundError("re_enqueue", 404)

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=True)
    )

    assert state == SummaryState.AI_SUMMARY_PROCESSING
    # 같은 본문(같은 요청 번호)을 큐 등록으로 보낸다
    assert _sent(innerpink_client.enqueue) == _sent(innerpink_client.re_enqueue)


@pytest.mark.parametrize(
    ("re_enqueue_error", "enqueue_error"),
    [
        (InnerpinkRequestError("re_enqueue", 500), None),
        (InnerpinkNotFoundError("re_enqueue", 404), InnerpinkRequestError("enqueue", 503)),
    ],
)
async def test_request_summary_update_failure_sets_fail(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
    re_enqueue_error: InnerpinkRequestError,
    enqueue_error: InnerpinkRequestError | None,
) -> None:
    _given(repository, _dispatch(mocker))
    innerpink_client.re_enqueue.side_effect = re_enqueue_error
    innerpink_client.enqueue.side_effect = enqueue_error

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=True)
    )

    assert state == SummaryState.AI_SUMMARY_FAIL
    if enqueue_error is None:
        innerpink_client.enqueue.assert_not_awaited()


async def test_request_summary_state_changed_while_sending_keeps_state(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker))
    # 보내는 사이에 다른 요청이 상태를 바꿨다
    locked = _dispatch(mocker)
    locked.summary_state = SummaryState.AI_SUMMARY_SUCCESS
    repository.get_dispatch_for_update.return_value = locked

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=False)
    )

    assert state == SummaryState.AI_SUMMARY_SUCCESS
    innerpink_client.enqueue.assert_awaited_once()
    repository.update_ai_requested.assert_not_awaited()
    repository.create_summary_state_log.assert_not_awaited()


async def test_request_summary_unknown_result_sends_nothing(
    service: AiSummaryService, repository: AsyncMock, innerpink_client: AsyncMock
) -> None:
    repository.find_dispatch.return_value = None

    state = await service.request_summary(
        AiSummaryRequestData(checkup_result_id=10, is_update=False)
    )

    assert state == SummaryState.REGISTERED
    innerpink_client.enqueue.assert_not_awaited()
    repository.update_ai_requested.assert_not_awaited()


async def test_request_summaries_error_in_one_continues_next(
    service: AiSummaryService, mocker: MockerFixture
) -> None:
    request_summary = mocker.patch.object(
        service,
        "request_summary",
        side_effect=[RuntimeError("db"), SummaryState.AI_SUMMARY_PROCESSING],
    )
    requests = [
        AiSummaryRequestData(checkup_result_id=1, is_update=False),
        AiSummaryRequestData(checkup_result_id=2, is_update=True),
    ]

    await service.request_summaries(requests)

    assert [call.args[0] for call in request_summary.await_args_list] == requests


def _locked(mocker: MockerFixture, summary_state: SummaryState) -> Mock:
    dispatch = _dispatch(mocker)
    dispatch.summary_state = summary_state
    return dispatch


@pytest.mark.parametrize(
    "summary_state", [SummaryState.AI_SUMMARY_PROCESSING, SummaryState.AI_SUMMARY_FAIL]
)
@pytest.mark.parametrize("kind", [SummaryKind.AI_PRIMARY, SummaryKind.AI_SECONDARY])
async def test_receive_summary_adds_row_and_sets_success(
    service: AiSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    summary_state: SummaryState,
    kind: SummaryKind,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _locked(mocker, summary_state)

    response = await service.receive_summary(_RESULT_KEY, kind, " 이상 소견 없음 ")

    assert response == AiSummaryCallbackResponse(
        result_key=_RESULT_KEY, summary_state=SummaryState.AI_SUMMARY_SUCCESS
    )
    repository.find_dispatch_by_result_key_for_update.assert_awaited_once_with(_RESULT_KEY)
    # 받은 그대로 둔다
    repository.create_ai_summary.assert_awaited_once_with(20, " 이상 소견 없음 ", kind)
    repository.update_summary_state.assert_awaited_once_with(20, SummaryState.AI_SUMMARY_SUCCESS)
    repository.create_summary_state_log.assert_awaited_once_with(
        20, SummaryState.AI_SUMMARY_SUCCESS, None
    )


@pytest.mark.parametrize("summary", ["", "  \n"])
async def test_receive_summary_blank_sets_fail_without_row(
    service: AiSummaryService, repository: AsyncMock, mocker: MockerFixture, summary: str
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _locked(
        mocker, SummaryState.AI_SUMMARY_PROCESSING
    )

    response = await service.receive_summary(_RESULT_KEY, SummaryKind.AI_PRIMARY, summary)

    assert response.summary_state == SummaryState.AI_SUMMARY_FAIL
    repository.create_ai_summary.assert_not_awaited()
    repository.update_summary_state.assert_awaited_once_with(20, SummaryState.AI_SUMMARY_FAIL)
    repository.create_summary_state_log.assert_awaited_once_with(
        20, SummaryState.AI_SUMMARY_FAIL, None
    )


async def test_receive_failure_sets_fail(
    service: AiSummaryService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _locked(
        mocker, SummaryState.AI_SUMMARY_PROCESSING
    )

    response = await service.receive_failure(_RESULT_KEY)

    assert response == AiSummaryCallbackResponse(
        result_key=_RESULT_KEY, summary_state=SummaryState.AI_SUMMARY_FAIL
    )
    repository.create_ai_summary.assert_not_awaited()
    repository.update_summary_state.assert_awaited_once_with(20, SummaryState.AI_SUMMARY_FAIL)


@pytest.mark.parametrize(
    "summary_state",
    [SummaryState.REGISTERED, SummaryState.AI_SUMMARY_SUCCESS, SummaryState.SUMMARY_CONFIRM],
)
async def test_receive_summary_not_requested_returns_409_and_changes_nothing(
    service: AiSummaryService,
    repository: AsyncMock,
    mocker: MockerFixture,
    summary_state: SummaryState,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _locked(mocker, summary_state)

    with pytest.raises(AiSummaryNotRequestedError) as error:
        await service.receive_summary(_RESULT_KEY, SummaryKind.AI_PRIMARY, "소견")

    assert error.value.details == [{"summaryState": summary_state}]
    repository.create_ai_summary.assert_not_awaited()
    repository.update_summary_state.assert_not_awaited()
    repository.create_summary_state_log.assert_not_awaited()


async def test_receive_failure_unknown_key_returns_404(
    service: AiSummaryService, repository: AsyncMock
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = None

    with pytest.raises(AiSummaryResultNotFoundError):
        await service.receive_failure(_RESULT_KEY)

    repository.update_summary_state.assert_not_awaited()
