import hashlib
import hmac
import re
from contextlib import nullcontext
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from pytest_mock import MockerFixture

from app.ai_summaries.exceptions import (
    AiCallbackResultNotFoundError,
    AiCallbackSmallCheckupNotFoundError,
    AiEvaluationRegenerateNotAllowedError,
    AiEvaluationRequestFailedError,
    AiSummaryAccessDeniedError,
    AiSummaryResultNotFoundError,
)
from app.ai_summaries.repository import AiSummaryRepository
from app.ai_summaries.schemas import (
    AiEvaluationFailureRequest,
    AiEvaluationRegenerateResponse,
    AiEvaluationSuccessRequest,
    AiSummaryRequestData,
)
from app.ai_summaries.service import AiSummaryService
from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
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
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    CheckupType,
    EvaluationLevel,
    EvaluationState,
)
from app.evaluation_ai_retries.service import EvaluationAiRetryService
from app.evaluation_classifications.schemas import EvaluationRowData
from app.evaluation_classifications.service import EvaluationClassificationService
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueEvaluationCheckupDetail, QueueRequest

_SECRET = "unit-test-only-ai-user-key-secret-" + "0" * 40  # pragma: allowlist secret
_RESULT_KEY = "6f1c7f0e-2b7a-4d4e-9a51-0d2b6f3c8e11"
# 형식 {종류}_{KST 날짜}_{uuid4 hex}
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
def center_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupCenterService, instance=True)
    mock.find_accessible_center_ids.return_value = None
    return mock


@pytest.fixture
def classification_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(EvaluationClassificationService, instance=True)

    async def change_state(dispatch: Mock, state: EvaluationState, _: int | None) -> None:
        dispatch.evaluation_state = state

    async def finish_failed(dispatch: Mock) -> None:
        dispatch.evaluation_state = EvaluationState.AI_FAILURE

    async def store_judgments(
        _: int, judgments: list[EvaluationRowData]
    ) -> list[EvaluationRowData]:
        return judgments

    async def finish(dispatch: Mock, _: list[EvaluationRowData]) -> None:
        dispatch.evaluation_state = EvaluationState.AI_SUCCESS

    mock.change_state.side_effect = change_state
    mock.finish_failed.side_effect = finish_failed
    mock.store_judgments.side_effect = store_judgments
    mock.finish.side_effect = finish
    mock.is_judgment_protected.return_value = False
    mock.can_reclassify.return_value = True
    mock.find_cancellable_schedule_ids.return_value = []
    return mock


@pytest.fixture
def retry_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(EvaluationAiRetryService, instance=True)
    mock.has_response.return_value = False
    mock.record_response.return_value = False
    return mock


@pytest.fixture
def service(
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    center_service: AsyncMock,
    classification_service: AsyncMock,
    retry_service: AsyncMock,
) -> AiSummaryService:
    return AiSummaryService(
        repository,
        innerpink_client,
        center_service,
        classification_service,
        retry_service,
        _SECRET,
    )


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
        evaluation_state=EvaluationState.REGISTERED,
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
        is_evaluation_use=True,
        evaluation_name="HDL콜레스테롤",
        evaluation_group="이상지질혈증",
        evaluation_sub_group="HDL 콜레스테롤",
        large_checkup=_named(mocker.Mock(spec=LargeCheckup, code="L01"), "혈액"),
        middle_checkup=_named(mocker.Mock(spec=MiddleCheckup, code="M01"), "지질"),
    )
    small_checkup.configure_mock(name="HDL 콜레스테롤")
    criteria = mocker.Mock(
        spec=SmallCheckupCriteria,
        id=7,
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
    repository.get_dispatch.return_value = dispatch

    async def update_transaction_id(_: int, transaction_id: str) -> None:
        dispatch.evaluation_transaction_id = transaction_id

    repository.update_evaluation_transaction_id.side_effect = update_transaction_id
    repository.find_details.return_value = details or []
    repository.find_evaluation_ranges.return_value = []
    repository.get_dispatch_for_update.return_value = dispatch


def _sent(innerpink_client_method: AsyncMock) -> QueueRequest:
    assert innerpink_client_method.await_args is not None
    request: QueueRequest = innerpink_client_method.await_args.args[0]
    return request


async def test_request_summary_create_sets_processing_before_enqueue(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    dispatch = _dispatch(mocker)
    _given(repository, dispatch, [_detail(mocker)])
    seen: list[tuple[EvaluationState, str]] = []

    async def enqueue(request: QueueRequest) -> None:
        # 보내는 순간 이미 분류중이고 이 요청 번호가 남아 있다
        assert dispatch.evaluation_transaction_id == request.transaction_id
        seen.append((dispatch.evaluation_state, request.transaction_id))

    innerpink_client.enqueue.side_effect = enqueue

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    innerpink_client.re_enqueue.assert_not_awaited()
    [(state, transaction_id)] = seen
    assert state == EvaluationState.AI_PROCESSING
    assert transaction_id.startswith("enq_")
    assert _TRANSACTION_ID.match(transaction_id)
    # 시스템이 바꾼 상태라 변경자가 없다
    classification_service.change_state.assert_awaited_once_with(
        dispatch, EvaluationState.AI_PROCESSING, None
    )
    classification_service.cancel_reservations.assert_awaited_once_with(20)
    classification_service.finish_failed.assert_not_awaited()


async def test_request_summary_reads_result_after_saving_transaction_id(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    # 먼저 읽으면 그사이 수정된 값이 최신 요청에 실리지 않는다
    dispatch = _dispatch(mocker)
    _given(repository, dispatch)

    async def find_details(_: int) -> list[Mock]:
        assert repository.update_evaluation_transaction_id.await_count == 1
        return []

    repository.find_details.side_effect = find_details

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=True))

    innerpink_client.re_enqueue.assert_awaited_once()
    classification_service.finish_failed.assert_not_awaited()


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
            QueueEvaluationCheckupDetail(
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
                is_evaluation_use=True,
                evaluation_name="HDL콜레스테롤",
                evaluation_group="이상지질혈증",
                evaluation_sub_group="HDL 콜레스테롤",
                evaluation_ranges=[],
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
    assert (sent_detail.is_evaluation_use, sent_detail.evaluation_ranges) == (False, [])
    assert (
        sent_detail.evaluation_name,
        sent_detail.evaluation_group,
        sent_detail.evaluation_sub_group,
    ) == (None, None, None)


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


@pytest.mark.parametrize("error", [InnerpinkRequestError("enqueue", 500), RuntimeError("boom")])
async def test_request_summary_enqueue_failure_finishes_classification(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    error: Exception,
) -> None:
    dispatch = _dispatch(mocker)
    _given(repository, dispatch)
    innerpink_client.enqueue.side_effect = error

    # 보내지 못해도 예외를 올리지 않는다
    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    classification_service.finish_failed.assert_awaited_once_with(dispatch)


@pytest.mark.parametrize(
    ("evaluation_state", "transaction_id"),
    [
        # 응답은 못 받았지만 콜백이 먼저 왔다
        (EvaluationState.AI_SUCCESS, None),
        # 그사이 새 요청이 나갔다
        (EvaluationState.AI_PROCESSING, "renq_other"),
    ],
)
async def test_request_summary_failure_after_callback_or_new_request_changes_nothing(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    evaluation_state: EvaluationState,
    transaction_id: str | None,
) -> None:
    dispatch = _dispatch(mocker)
    _given(repository, dispatch)

    async def enqueue(_: QueueRequest) -> None:
        dispatch.evaluation_state = evaluation_state
        if transaction_id is not None:
            dispatch.evaluation_transaction_id = transaction_id
        raise InnerpinkRequestError("enqueue", None)

    innerpink_client.enqueue.side_effect = enqueue

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    classification_service.finish_failed.assert_not_awaited()


async def test_request_summary_update_re_enqueues(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _given(repository, _dispatch(mocker))

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=True))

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

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=True))

    # 같은 본문(같은 요청 번호)을 큐 등록으로 보낸다
    assert _sent(innerpink_client.enqueue) == _sent(innerpink_client.re_enqueue)


@pytest.mark.parametrize(
    ("re_enqueue_error", "enqueue_error"),
    [
        (InnerpinkRequestError("re_enqueue", 500), None),
        (InnerpinkNotFoundError("re_enqueue", 404), InnerpinkRequestError("enqueue", 503)),
    ],
)
async def test_request_summary_update_failure_finishes_classification(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    re_enqueue_error: InnerpinkRequestError,
    enqueue_error: InnerpinkRequestError | None,
) -> None:
    _given(repository, _dispatch(mocker))
    innerpink_client.re_enqueue.side_effect = re_enqueue_error
    innerpink_client.enqueue.side_effect = enqueue_error

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=True))

    if enqueue_error is None:
        innerpink_client.enqueue.assert_not_awaited()
    classification_service.finish_failed.assert_awaited_once()


@pytest.mark.parametrize(
    "evaluation_state",
    [
        EvaluationState.REGISTERED,
        EvaluationState.AI_PROCESSING,
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_FAILURE,
    ],
)
async def test_request_summary_evaluation_before_confirm_sets_processing(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    evaluation_state: EvaluationState,
) -> None:
    dispatch = _dispatch(mocker)
    dispatch.evaluation_state = evaluation_state
    _given(repository, dispatch)

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=True))

    classification_service.change_state.assert_awaited_once_with(
        dispatch, EvaluationState.AI_PROCESSING, None
    )


@pytest.mark.parametrize(
    "evaluation_state",
    [EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT],
)
async def test_request_summary_confirmed_evaluation_keeps_state(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    evaluation_state: EvaluationState,
) -> None:
    dispatch = _dispatch(mocker)
    dispatch.evaluation_state = evaluation_state
    _given(repository, dispatch)
    innerpink_client.re_enqueue.side_effect = InnerpinkRequestError("re_enqueue", 500)

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=True))

    # 확정 뒤 유소견은 덮지 않는다. 보내지 못해도 같다
    innerpink_client.re_enqueue.assert_awaited_once()
    classification_service.change_state.assert_not_awaited()
    classification_service.cancel_reservations.assert_not_awaited()
    classification_service.finish_failed.assert_not_awaited()


async def test_request_summary_unknown_result_sends_nothing(
    service: AiSummaryService, repository: AsyncMock, innerpink_client: AsyncMock
) -> None:
    repository.find_dispatch.return_value = None

    await service.request_summary(AiSummaryRequestData(checkup_result_id=10, is_update=False))

    innerpink_client.enqueue.assert_not_awaited()
    repository.update_evaluation_transaction_id.assert_not_awaited()


async def test_request_summaries_error_in_one_continues_next(
    service: AiSummaryService, mocker: MockerFixture
) -> None:
    request_summary = mocker.patch.object(
        service,
        "request_summary",
        side_effect=[RuntimeError("db"), None],
    )
    requests = [
        AiSummaryRequestData(checkup_result_id=1, is_update=False),
        AiSummaryRequestData(checkup_result_id=2, is_update=True),
    ]

    await service.request_summaries(requests)

    assert [call.args[0] for call in request_summary.await_args_list] == requests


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


_EVALUATION_TRANSACTION_ID = "enq_20261221_0123456789abcdef0123456789abcdef"


def _evaluation_dispatch(
    mocker: MockerFixture,
    evaluation_state: EvaluationState = EvaluationState.AI_PROCESSING,
    transaction_id: str | None = _EVALUATION_TRANSACTION_ID,
) -> Mock:
    dispatch: Mock = mocker.Mock(
        spec=CheckupResultDispatch,
        id=20,
        evaluation_state=evaluation_state,
        evaluation_transaction_id=transaction_id,
    )
    return dispatch


def _success(
    evaluations: list[dict[str, Any]], transaction_id: str | None = _EVALUATION_TRANSACTION_ID
) -> AiEvaluationSuccessRequest:
    return AiEvaluationSuccessRequest.model_validate(
        {"result_key": _RESULT_KEY, "transaction_id": transaction_id, "evaluations": evaluations}
    )


def _evaluation_item(code: str, level: int | None, **fields: Any) -> dict[str, Any]:
    return {"small_checkup_code": code, "level": level, "origin_value": "160", **fields}


async def test_receive_evaluation_saves_judgments_and_returns_received(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    dispatch = _evaluation_dispatch(mocker)
    repository.find_dispatch_by_result_key_for_update.return_value = dispatch
    repository.find_small_checkup_ids_by_codes.return_value = {"CH1": 1, "CH2": 2}

    response = await service.receive_evaluation(
        _success(
            [
                _evaluation_item("CH1", 3, ai_ref_value="100 미만", ai_ref_unit="mg/dL"),
                _evaluation_item("CH2", None, fail_reason="out_of_range"),
            ]
        )
    )

    assert response.state == 3
    assert [item.level for item in response.evaluations or []] == [3, None]
    repository.find_dispatch_by_result_key_for_update.assert_awaited_once_with(_RESULT_KEY)
    high = EvaluationLevel.HIGH
    classification_service.store_judgments.assert_awaited_once_with(
        dispatch.id,
        [
            EvaluationRowData(1, high, high, "160", "100 미만", "mg/dL", None),
            EvaluationRowData(2, None, None, "160", None, None, "out_of_range"),
        ],
    )


@pytest.mark.parametrize(
    ("level", "number"), [(EvaluationLevel.LOW, 1), (EvaluationLevel.MEDIUM, 2)]
)
async def test_receive_evaluation_maps_legacy_level(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    level: EvaluationLevel,
    number: int,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(mocker)
    repository.find_small_checkup_ids_by_codes.return_value = {"CH1": 1}

    await service.receive_evaluation(_success([_evaluation_item("CH1", number)]))

    [rows] = classification_service.store_judgments.await_args.args[1:]
    assert rows[0].level == level


@pytest.mark.parametrize(
    ("fail_reason", "saved"),
    [(None, "ai_unresolved"), ("", "ai_unresolved"), ("out_of_range", "out_of_range")],
)
async def test_receive_evaluation_saves_fail_reason(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    fail_reason: str | None,
    saved: str,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(mocker)
    repository.find_small_checkup_ids_by_codes.return_value = {"CH1": 1}

    await service.receive_evaluation(
        _success([_evaluation_item("CH1", None, fail_reason=fail_reason)])
    )

    [rows] = classification_service.store_judgments.await_args.args[1:]
    assert rows[0].fail_reason == saved


async def test_receive_evaluation_level_present_drops_fail_reason(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(mocker)
    repository.find_small_checkup_ids_by_codes.return_value = {"CH1": 1}

    await service.receive_evaluation(
        _success([_evaluation_item("CH1", 2, fail_reason="out_of_range")])
    )

    [rows] = classification_service.store_judgments.await_args.args[1:]
    assert rows[0].fail_reason is None


async def test_receive_evaluation_unknown_result_raises_not_found(
    service: AiSummaryService, repository: AsyncMock
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = None

    with pytest.raises(AiCallbackResultNotFoundError) as error:
        await service.receive_evaluation(_success([]))

    assert error.value.detail == f"검진결과 KEY: {_RESULT_KEY}"


async def test_receive_evaluation_unknown_code_raises_and_saves_nothing(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(mocker)
    repository.find_small_checkup_ids_by_codes.return_value = {"CH1": 1}

    with pytest.raises(AiCallbackSmallCheckupNotFoundError) as error:
        await service.receive_evaluation(
            _success([_evaluation_item("CH1", 1), _evaluation_item("CH9", 1)])
        )

    assert error.value.detail == "소검사 정보를 찾을 수 없습니다: ['CH9']"
    classification_service.store_judgments.assert_not_awaited()


@pytest.mark.parametrize(
    ("stored", "received", "is_saved"),
    [
        (_EVALUATION_TRANSACTION_ID, _EVALUATION_TRANSACTION_ID, True),
        (_EVALUATION_TRANSACTION_ID, None, True),
        (None, "enq_other", True),
        (_EVALUATION_TRANSACTION_ID, "enq_other", False),
    ],
)
async def test_receive_evaluation_checks_latest_transaction(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    stored: str | None,
    received: str | None,
    is_saved: bool,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(
        mocker, transaction_id=stored
    )
    repository.find_small_checkup_ids_by_codes.return_value = {}

    response = await service.receive_evaluation(_success([], transaction_id=received))

    assert (classification_service.store_judgments.await_count == 1) is is_saved
    assert response.state == (3 if is_saved else 2)
    if not is_saved:
        assert response.evaluations is None


async def test_receive_evaluation_protected_returns_stored(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(
        mocker, EvaluationState.AI_SUCCESS
    )
    classification_service.is_judgment_protected.return_value = True
    small_checkup = mocker.Mock(spec=SmallCheckup, code="CH1")
    repository.find_evaluations.return_value = [
        mocker.Mock(
            small_checkup=small_checkup,
            level=EvaluationLevel.HIGH,
            origin_value="160",
            ai_ref_value=None,
            ai_ref_unit=None,
        )
    ]

    response = await service.receive_evaluation(_success([_evaluation_item("CH1", 1)]))

    assert response.state == 3
    assert [(item.small_checkup_code, item.level) for item in response.evaluations or []] == [
        ("CH1", 3)
    ]
    repository.find_evaluations.assert_awaited_once_with(20)
    classification_service.store_judgments.assert_not_awaited()


@pytest.mark.parametrize(
    "evaluation_state", [EvaluationState.REGISTERED, EvaluationState.AI_PROCESSING]
)
async def test_receive_evaluation_failure_finishes_classification(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    evaluation_state: EvaluationState,
) -> None:
    dispatch = _evaluation_dispatch(mocker, evaluation_state)
    repository.find_dispatch_by_result_key_for_update.return_value = dispatch

    response = await service.receive_evaluation_failure(
        AiEvaluationFailureRequest(result_key=_RESULT_KEY, transaction_id=None)
    )

    assert (response.state, response.evaluations) == (4, None)
    classification_service.finish_failed.assert_awaited_once_with(dispatch)


@pytest.mark.parametrize(
    ("evaluation_state", "transaction_id", "state"),
    [
        (EvaluationState.AI_CONFIRM, None, 5),
        # 분류가 끝난 판정을 뒤늦은 실패로 덮지 않는다
        (EvaluationState.AI_SUCCESS, None, 3),
        (EvaluationState.AI_FAILURE, None, 4),
        (EvaluationState.AI_PROCESSING, "enq_other", 2),
    ],
)
async def test_receive_evaluation_failure_not_classifying_or_stale_changes_nothing(
    service: AiSummaryService,
    repository: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    evaluation_state: EvaluationState,
    transaction_id: str | None,
    state: int,
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = _evaluation_dispatch(
        mocker, evaluation_state
    )

    response = await service.receive_evaluation_failure(
        AiEvaluationFailureRequest(result_key=_RESULT_KEY, transaction_id=transaction_id)
    )

    assert response.state == state
    classification_service.finish_failed.assert_not_awaited()


async def test_receive_evaluation_failure_unknown_result_raises_not_found(
    service: AiSummaryService, repository: AsyncMock
) -> None:
    repository.find_dispatch_by_result_key_for_update.return_value = None

    with pytest.raises(AiCallbackResultNotFoundError):
        await service.receive_evaluation_failure(AiEvaluationFailureRequest(result_key="x"))


def _evaluation_regenerable(
    mocker: MockerFixture, repository: AsyncMock, evaluation_state: EvaluationState
) -> Mock:
    dispatch = _dispatch(mocker, center_id=7)
    dispatch.evaluation_state = evaluation_state
    _given(repository, dispatch)
    return dispatch


async def test_regenerate_evaluation_sets_processing_before_sending(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    dispatch = _evaluation_regenerable(mocker, repository, EvaluationState.AI_SUCCESS)
    classification_service.find_cancellable_schedule_ids.return_value = [5, 6]
    started_at = datetime.now(UTC)

    async def regenerate(examinee_id: str, transaction_id: str) -> None:
        assert examinee_id == _RESULT_KEY
        assert re.match(r"^rgn_\d{8}_[0-9a-f]{32}$", transaction_id)
        assert dispatch.evaluation_transaction_id == transaction_id
        assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING
        # 예약은 요청이 접수된 뒤에 취소한다
        classification_service.cancel_schedules.assert_not_awaited()

    innerpink_client.regenerate_evaluation.side_effect = regenerate

    response = await service.regenerate_evaluation(10, _ADMIN)

    assert response == AiEvaluationRegenerateResponse(
        id=10, evaluation_state=EvaluationState.AI_PROCESSING
    )
    innerpink_client.regenerate_evaluation.assert_awaited_once()
    # 누른 계정이 변경자다
    classification_service.change_state.assert_awaited_once_with(
        dispatch, EvaluationState.AI_PROCESSING, 1
    )
    classification_service.cancel_schedules.assert_awaited_once_with(20, [5, 6], 1)
    dispatch_id, edited_at = repository.mark_evaluation_edited.await_args.args
    assert dispatch_id == 20
    assert started_at <= edited_at <= datetime.now(UTC)


async def test_regenerate_evaluation_not_allowed_raises_without_sending(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _evaluation_regenerable(mocker, repository, EvaluationState.AI_CONFIRM)
    classification_service.can_reclassify.return_value = False

    with pytest.raises(AiEvaluationRegenerateNotAllowedError) as error:
        await service.regenerate_evaluation(10, _ADMIN)

    assert error.value.details == [{"evaluationState": EvaluationState.AI_CONFIRM}]
    innerpink_client.regenerate_evaluation.assert_not_awaited()
    classification_service.change_state.assert_not_awaited()
    repository.update_evaluation_transaction_id.assert_not_awaited()


async def test_regenerate_evaluation_send_failure_after_callback_keeps_new_state(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    dispatch = _evaluation_regenerable(mocker, repository, EvaluationState.AI_FAILURE)

    async def regenerate(*_: str) -> None:
        # 응답은 못 받았지만 콜백이 먼저 와서 분류가 끝났다
        dispatch.evaluation_state = EvaluationState.AI_SUCCESS
        raise InnerpinkRequestError("regenerate_evaluation", None)

    innerpink_client.regenerate_evaluation.side_effect = regenerate

    with pytest.raises(AiEvaluationRequestFailedError):
        await service.regenerate_evaluation(10, _ADMIN)

    assert dispatch.evaluation_state == EvaluationState.AI_SUCCESS
    classification_service.finish_failed.assert_not_awaited()


async def test_regenerate_evaluation_send_failure_raises_and_restores_state(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    dispatch = _evaluation_regenerable(mocker, repository, EvaluationState.AI_FAILURE)
    innerpink_client.regenerate_evaluation.side_effect = InnerpinkRequestError(
        "regenerate_evaluation", 500
    )

    with pytest.raises(AiEvaluationRequestFailedError) as error:
        await service.regenerate_evaluation(10, _ADMIN)

    assert error.value.details == [{"checkupResultId": 10}]
    assert dispatch.evaluation_state == EvaluationState.AI_FAILURE
    assert classification_service.change_state.await_args.args == (
        dispatch,
        EvaluationState.AI_FAILURE,
        1,
    )
    classification_service.cancel_schedules.assert_not_awaited()
    repository.mark_evaluation_edited.assert_not_awaited()


async def test_regenerate_evaluation_unexpected_error_restores_state_and_raises(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    dispatch = _evaluation_regenerable(mocker, repository, EvaluationState.AI_SUCCESS)
    innerpink_client.regenerate_evaluation.side_effect = RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await service.regenerate_evaluation(10, _ADMIN)

    assert dispatch.evaluation_state == EvaluationState.AI_SUCCESS
    classification_service.finish_failed.assert_not_awaited()


@pytest.mark.parametrize(
    "evaluation_state", [EvaluationState.REGISTERED, EvaluationState.AI_PROCESSING]
)
async def test_regenerate_evaluation_send_failure_while_classifying_finishes(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    classification_service: AsyncMock,
    mocker: MockerFixture,
    evaluation_state: EvaluationState,
) -> None:
    # 이전 요청의 콜백은 이미 버리기로 해서 분류중으로 되돌리지 않는다
    dispatch = _evaluation_regenerable(mocker, repository, evaluation_state)
    innerpink_client.regenerate_evaluation.side_effect = InnerpinkRequestError(
        "regenerate_evaluation", 500
    )

    with pytest.raises(AiEvaluationRequestFailedError):
        await service.regenerate_evaluation(10, _ADMIN)

    classification_service.finish_failed.assert_awaited_once_with(dispatch)


async def test_regenerate_evaluation_unknown_result_raises_not_found(
    service: AiSummaryService, repository: AsyncMock, innerpink_client: AsyncMock
) -> None:
    repository.find_dispatch.return_value = None

    with pytest.raises(AiSummaryResultNotFoundError):
        await service.regenerate_evaluation(10, _ADMIN)

    innerpink_client.regenerate_evaluation.assert_not_awaited()


async def test_regenerate_evaluation_out_of_scope_raises_access_denied(
    service: AiSummaryService,
    repository: AsyncMock,
    innerpink_client: AsyncMock,
    center_service: AsyncMock,
    mocker: MockerFixture,
) -> None:
    _evaluation_regenerable(mocker, repository, EvaluationState.AI_SUCCESS)
    center_service.find_accessible_center_ids.return_value = [8]

    with pytest.raises(AiSummaryAccessDeniedError):
        await service.regenerate_evaluation(10, _ADMIN)

    innerpink_client.regenerate_evaluation.assert_not_awaited()
