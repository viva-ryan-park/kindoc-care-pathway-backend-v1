"""유소견 AI 자동 재시도 통합 테스트 — 콜백과 다시 보내는 작업, 실제 MySQL."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import get_settings
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationEvent,
    EvaluationAiRetry,
    SmallCheckup,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import EvaluationState
from app.enums.evaluation_ai_retries import (
    EvaluationAiRetryOutcome,
    EvaluationAiRetryStatus,
    EvaluationAiRetryStopReason,
)
from app.evaluation_ai_retries.dependencies import (
    build_evaluation_ai_retry_send_service,
    get_evaluation_ai_retry_service,
)
from app.evaluation_ai_retries.repository import EvaluationAiRetryRepository
from app.evaluation_ai_retries.service import EvaluationAiRetrySendService, EvaluationAiRetryService
from app.integrations.innerpink.dependencies import get_innerpink_client
from tests.conftest import TEST_AI_CALLBACK_API_KEY
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import create_checkup_result_dispatch
from tests.integration.conftest import FakeInnerpink
from tests.logins import post_login

_Outcome = EvaluationAiRetryOutcome
_Reason = EvaluationAiRetryStopReason
_Status = EvaluationAiRetryStatus
_REGENERATE_PATH = "/finding-classification/regenerate"
_TRANSACTION_ID = "enq_20261230_0123456789abcdef0123456789abcdef"

SendServiceFactory = Callable[..., EvaluationAiRetrySendService]


@pytest.fixture(autouse=True)
def _enabled(app: FastAPI) -> Iterator[None]:
    """콜백과 요청 API 는 자동 재시도를 켠 상태로 시험한다."""
    app.dependency_overrides[get_evaluation_ai_retry_service] = lambda: EvaluationAiRetryService(
        EvaluationAiRetryRepository(), is_enabled=True
    )
    yield
    app.dependency_overrides.pop(get_evaluation_ai_retry_service, None)


@pytest.fixture
def send_service(app: FastAPI) -> SendServiceFactory:
    """다시 보내는 작업. AI 서버 대신 innerpink fixture 가 받는다."""

    def build(*, is_enabled: bool = True) -> EvaluationAiRetrySendService:
        settings = get_settings().model_copy(update={"evaluation_ai_retry_enabled": is_enabled})
        service = build_evaluation_ai_retry_send_service(settings)
        service.innerpink_client = app.dependency_overrides[get_innerpink_client]()
        return service

    return build


async def _given(
    state: EvaluationState = EvaluationState.AI_PROCESSING,
    transaction_id: str = _TRANSACTION_ID,
    **fields: Any,
) -> tuple[CheckupResultDispatch, EvaluationAiRetry]:
    """AI 판정을 요청한 진행 상태와 재시도 줄. 기본은 최초 요청의 응답을 기다리는 중이다."""
    dispatch = await create_checkup_result_dispatch()
    dispatch.evaluation_state = state
    dispatch.evaluation_transaction_id = transaction_id
    await dispatch.save()
    deadline_at = datetime.now(UTC) + timedelta(hours=48)
    values: dict[str, Any] = {
        "status": _Status.WAITING,
        "attempt_count": 1,
        "deadline_at": deadline_at,
        "next_action_at": deadline_at,
    }
    retry = await EvaluationAiRetry.create(
        dispatch=dispatch, transaction_id=transaction_id, **{**values, **fields}
    )
    return dispatch, retry


async def _given_ready(**fields: Any) -> tuple[CheckupResultDispatch, EvaluationAiRetry]:
    """다음 요청 시각이 된 재시도."""
    values: dict[str, Any] = {
        "status": _Status.READY,
        "next_action_at": datetime.now(UTC) - timedelta(minutes=1),
        "last_outcome": _Outcome.PROCESSING_FAILED,
    }
    return await _given(**{**values, **fields})


async def _success(
    client: AsyncClient,
    dispatch: CheckupResultDispatch,
    fail_reasons: dict[str, str | None],
    transaction_id: str | None = _TRANSACTION_ID,
) -> int:
    """성공 콜백. 응답의 숫자 상태를 돌려준다."""
    response = await client.post(
        "/api/v1/result/evaluation/callback/success",
        json={
            "result_key": (await dispatch.checkup_result).result_key,
            "transaction_id": transaction_id,
            "evaluations": [
                {
                    "small_checkup_code": code,
                    "level": 3 if reason is None else None,
                    "origin_value": "160",
                    "fail_reason": reason,
                }
                for code, reason in fail_reasons.items()
            ],
        },
        headers={"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY},
    )
    assert response.status_code == 201
    state: int = response.json()["state"]
    return state


async def _failure(
    client: AsyncClient,
    dispatch: CheckupResultDispatch,
    transaction_id: str | None = _TRANSACTION_ID,
) -> int:
    """실패 콜백. 응답의 숫자 상태를 돌려준다."""
    response = await client.post(
        "/api/v1/result/evaluation/callback/failure",
        json={
            "result_key": (await dispatch.checkup_result).result_key,
            "transaction_id": transaction_id,
            "error": "failed",
        },
        headers={"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY},
    )
    assert response.status_code == 201
    state: int = response.json()["state"]
    return state


async def _items() -> tuple[SmallCheckup, SmallCheckup]:
    return (
        await create_small_checkup(code="CH1", is_evaluation_use=True),
        await create_small_checkup(code="CH2", is_evaluation_use=True),
    )


def _assert_near(actual: datetime | None, delay: timedelta) -> None:
    assert actual is not None
    assert abs(actual - (datetime.now(UTC) + delay)) < timedelta(minutes=1)


async def _state(dispatch: CheckupResultDispatch) -> EvaluationState:
    return (await CheckupResultDispatch.get(id=dispatch.id)).evaluation_state


# 콜백


async def test_unresolved_callback_saves_judgments_and_keeps_classifying(
    client: AsyncClient,
) -> None:
    dispatch, retry = await _given()
    await _items()

    # 2 = 분류중
    assert await _success(client, dispatch, {"CH1": None, "CH2": "ai_unresolved"}) == 2

    # 받은 판정은 저장하고, 분류는 끝내지 않는다
    assert await CheckupResultEvaluation.filter(dispatch_id=dispatch.id).count() == 2
    assert await _state(dispatch) == EvaluationState.AI_PROCESSING
    assert not await CheckupResultEvaluationEvent.exists(dispatch_id=dispatch.id)
    await retry.refresh_from_db()
    assert (retry.status, retry.attempt_count, retry.unresolved_count) == (_Status.READY, 1, 1)
    assert retry.last_outcome == _Outcome.AI_UNRESOLVED
    assert retry.stop_reason is None
    _assert_near(retry.next_action_at, timedelta(minutes=30))


async def test_third_unresolved_callback_finishes(client: AsyncClient) -> None:
    dispatch, retry = await _given(attempt_count=3, unresolved_count=2)
    await _items()

    assert await _success(client, dispatch, {"CH1": None, "CH2": "ai_unresolved"}) == 3

    await retry.refresh_from_db()
    assert (retry.status, retry.unresolved_count) == (_Status.DONE, 3)
    assert (retry.stop_reason, retry.next_action_at) == (_Reason.LIMIT, None)


@pytest.mark.parametrize(
    ("reason", "outcome"), [(None, _Outcome.SUCCESS), ("out_of_range", _Outcome.OUT_OF_RANGE)]
)
async def test_resolved_callback_finishes(
    client: AsyncClient, reason: str | None, outcome: EvaluationAiRetryOutcome
) -> None:
    dispatch, retry = await _given()
    await _items()

    assert await _success(client, dispatch, {"CH1": None, "CH2": reason}) == 3

    assert await CheckupResultEvaluationEvent.exists(dispatch_id=dispatch.id)
    await retry.refresh_from_db()
    assert (retry.status, retry.last_outcome) == (_Status.DONE, outcome)
    assert retry.stop_reason == _Reason.COMPLETED


async def test_unresolved_unmanaged_item_is_not_retried(client: AsyncClient) -> None:
    dispatch, retry = await _given()
    await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_small_checkup(code="CH2", is_evaluation_use=False)

    assert await _success(client, dispatch, {"CH1": None, "CH2": "ai_unresolved"}) == 3

    await retry.refresh_from_db()
    assert retry.last_outcome == _Outcome.SUCCESS


# 요청 번호 없는 실패는 마지막 요청의 실패로 본다
@pytest.mark.parametrize("transaction_id", [_TRANSACTION_ID, None])
async def test_failure_callback_keeps_classifying(
    client: AsyncClient, transaction_id: str | None
) -> None:
    dispatch, retry = await _given(attempt_count=2)

    assert await _failure(client, dispatch, transaction_id) == 2

    await retry.refresh_from_db()
    assert (retry.status, retry.last_outcome) == (_Status.READY, _Outcome.PROCESSING_FAILED)
    assert (retry.attempt_count, retry.unresolved_count) == (2, 0)
    _assert_near(retry.next_action_at, timedelta(minutes=20))


async def test_success_callback_without_transaction_id_finishes(client: AsyncClient) -> None:
    dispatch, retry = await _given()
    await _items()

    assert await _success(client, dispatch, {"CH1": None, "CH2": "ai_unresolved"}, None) == 3

    await retry.refresh_from_db()
    assert retry.last_outcome is None


async def test_repeated_callback_is_not_counted_again(client: AsyncClient) -> None:
    dispatch, retry = await _given()
    await _items()
    await _success(client, dispatch, {"CH1": "ai_unresolved"})
    await retry.refresh_from_db()
    next_action_at = retry.next_action_at

    assert await _success(client, dispatch, {"CH1": "ai_unresolved"}) == 2
    assert await _failure(client, dispatch) == 2

    await retry.refresh_from_db()
    assert (retry.unresolved_count, retry.next_action_at) == (1, next_action_at)
    assert retry.last_outcome == _Outcome.AI_UNRESOLVED
    # 기다리는 중에 다 판정한 응답이 오면 끝낸다
    assert await _success(client, dispatch, {"CH1": None}) == 3
    await retry.refresh_from_db()
    assert retry.stop_reason == _Reason.COMPLETED


async def test_callback_after_setting_off_finishes(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[get_evaluation_ai_retry_service] = lambda: EvaluationAiRetryService(
        EvaluationAiRetryRepository(), is_enabled=False
    )
    dispatch, retry = await _given()

    # 4 = 분류실패
    assert await _failure(client, dispatch) == 4

    await retry.refresh_from_db()
    assert (retry.status, retry.stop_reason) == (_Status.DONE, _Reason.DISABLED)


async def test_callback_without_retry_row_finishes(client: AsyncClient) -> None:
    dispatch, retry = await _given()
    await retry.delete()

    assert await _failure(client, dispatch) == 4


async def test_callback_after_retry_ended_is_not_scheduled_again(client: AsyncClient) -> None:
    dispatch, retry = await _given(
        status=_Status.DONE, next_action_at=None, stop_reason=_Reason.LIMIT
    )

    assert await _failure(client, dispatch) == 4

    await retry.refresh_from_db()
    assert (retry.status, retry.stop_reason) == (_Status.DONE, _Reason.LIMIT)


async def test_callback_after_classification_leaves_retry(client: AsyncClient) -> None:
    dispatch, retry = await _given(EvaluationState.AI_SUCCESS)
    await _items()

    assert await _success(client, dispatch, {"CH1": None, "CH2": "ai_unresolved"}) == 3

    await retry.refresh_from_db()
    assert retry.status == _Status.WAITING
    assert retry.last_outcome is None


# 요청


async def _regenerate(client: AsyncClient, dispatch: CheckupResultDispatch) -> int:
    account = await create_account(account_role=AccountRole.ADMIN)
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    response = await client.post(
        f"/api/v1/checkup-results/{dispatch.checkup_result_id}/evaluation/regeneration",
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )
    return response.status_code


async def test_new_request_creates_retry(client: AsyncClient, innerpink: FakeInnerpink) -> None:
    dispatch, old_retry = await _given_ready()

    assert await _regenerate(client, dispatch) == 200

    retry = await EvaluationAiRetry.exclude(id=old_retry.id).get(dispatch_id=dispatch.id)
    assert retry.transaction_id == innerpink.requests[0].url.params["transaction_id"]
    assert (retry.status, retry.attempt_count) == (_Status.WAITING, 1)
    assert retry.next_action_at == retry.deadline_at
    _assert_near(retry.deadline_at, timedelta(hours=48))


async def test_new_request_without_setting_creates_no_retry(
    app: FastAPI, client: AsyncClient
) -> None:
    app.dependency_overrides.pop(get_evaluation_ai_retry_service)
    dispatch = await create_checkup_result_dispatch()

    assert await _regenerate(client, dispatch) == 200

    assert not await EvaluationAiRetry.exists()


async def test_request_failure_after_callback_leaves_retry(
    app: FastAPI, client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    """응답은 받지 못했지만 콜백이 먼저 와서 다시 요청하기로 했으면 되돌리지 않는다."""
    dispatch, _ = await _given(EvaluationState.AI_SUCCESS)
    innerpink.status_codes[_REGENERATE_PATH] = 500
    send = innerpink.handle

    async def handle(request: httpx.Request) -> httpx.Response:
        await _failure(client, dispatch, request.url.params["transaction_id"])
        return send(request)

    make_client = app.dependency_overrides[get_innerpink_client]

    def make() -> Any:
        innerpink_client = make_client()
        innerpink_client._transport = httpx.MockTransport(handle)
        return innerpink_client

    app.dependency_overrides[get_innerpink_client] = make

    assert await _regenerate(client, dispatch) == 502

    assert await _state(dispatch) == EvaluationState.AI_PROCESSING
    saved = await CheckupResultDispatch.get(id=dispatch.id)
    retry = await EvaluationAiRetry.get(transaction_id=saved.evaluation_transaction_id)
    assert retry.status == _Status.READY


# 다시 보내는 작업


async def test_cycle_sends_again_with_same_transaction_id(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    dispatch, retry = await _given_ready(attempt_count=2)

    await send_service().run_cycle(datetime.now(UTC))

    [request] = innerpink.requests
    assert request.url.path == _REGENERATE_PATH
    assert dict(request.url.params) == {
        "examinee_id": (await dispatch.checkup_result).result_key,
        "transaction_id": _TRANSACTION_ID,
    }
    await retry.refresh_from_db()
    assert (retry.status, retry.attempt_count) == (_Status.WAITING, 3)
    assert retry.next_action_at == retry.deadline_at
    assert await _state(dispatch) == EvaluationState.AI_PROCESSING


async def test_cycle_skips_not_due(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    await _given_ready(next_action_at=datetime.now(UTC) + timedelta(minutes=5))

    await send_service().run_cycle(datetime.now(UTC))

    assert innerpink.requests == []


async def test_claimed_retry_is_not_sent_twice(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    """다른 서버가 같은 줄을 먼저 집었으면 보내지 않는다."""
    dispatch, _ = await _given_ready()
    service = send_service()

    await service._process(dispatch.id, _TRANSACTION_ID)
    await service._process(dispatch.id, _TRANSACTION_ID)

    assert len(innerpink.requests) == 1


async def test_deadline_finishes_as_failure(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    """콜백이 끝내 오지 않은 요청도 기한에 끝난다."""
    past = datetime.now(UTC) - timedelta(minutes=1)
    dispatch, retry = await _given(deadline_at=past, next_action_at=past)

    await send_service().run_cycle(datetime.now(UTC))

    assert innerpink.requests == []
    assert await _state(dispatch) == EvaluationState.AI_FAILURE
    await retry.refresh_from_db()
    assert (retry.status, retry.stop_reason) == (_Status.DONE, _Reason.DEADLINE)


async def test_superseded_retry_ends_without_touching_new_request(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    dispatch, retry = await _given_ready()
    await CheckupResultDispatch.filter(id=dispatch.id).update(evaluation_transaction_id="rgn_new")

    await send_service().run_cycle(datetime.now(UTC))

    assert innerpink.requests == []
    assert await _state(dispatch) == EvaluationState.AI_PROCESSING
    await retry.refresh_from_db()
    assert retry.stop_reason == _Reason.SUPERSEDED


async def test_setting_off_ends_ready_before_due_and_keeps_waiting(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    ready_dispatch, ready = await _given_ready(
        next_action_at=datetime.now(UTC) + timedelta(hours=1)
    )
    waiting_dispatch, waiting = await _given(transaction_id="enq_waiting")

    await send_service(is_enabled=False).run_cycle(datetime.now(UTC))

    assert innerpink.requests == []
    assert await _state(ready_dispatch) == EvaluationState.AI_FAILURE
    await ready.refresh_from_db()
    assert ready.stop_reason == _Reason.DISABLED
    # 이미 보낸 요청의 응답은 기다린다
    assert await _state(waiting_dispatch) == EvaluationState.AI_PROCESSING
    await waiting.refresh_from_db()
    assert waiting.status == _Status.WAITING


async def test_refused_request_is_scheduled_again(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    innerpink.status_codes[_REGENERATE_PATH] = 503
    dispatch, retry = await _given_ready()

    await send_service().run_cycle(datetime.now(UTC))

    assert len(innerpink.requests) == 1
    assert await _state(dispatch) == EvaluationState.AI_PROCESSING
    await retry.refresh_from_db()
    assert (retry.status, retry.attempt_count) == (_Status.READY, 2)
    _assert_near(retry.next_action_at, timedelta(minutes=20))


async def test_refused_tenth_request_finishes_as_failure(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    innerpink.status_codes[_REGENERATE_PATH] = 503
    dispatch, retry = await _given_ready(attempt_count=9)

    await send_service().run_cycle(datetime.now(UTC))

    assert await _state(dispatch) == EvaluationState.AI_FAILURE
    await retry.refresh_from_db()
    assert (retry.attempt_count, retry.stop_reason) == (10, _Reason.LIMIT)


async def test_unclear_failure_waits_for_callback(
    send_service: SendServiceFactory, innerpink: FakeInnerpink
) -> None:
    innerpink.status_codes[_REGENERATE_PATH] = 500
    dispatch, retry = await _given_ready()

    await send_service().run_cycle(datetime.now(UTC))

    assert await _state(dispatch) == EvaluationState.AI_PROCESSING
    await retry.refresh_from_db()
    assert (retry.status, retry.next_action_at) == (_Status.WAITING, retry.deadline_at)


@pytest.mark.parametrize(
    ("status", "attempt_count"), [(_Status.READY, 2), (_Status.DONE, 2), (_Status.WAITING, 3)]
)
async def test_refusal_after_callback_or_next_attempt_changes_nothing(
    send_service: SendServiceFactory, status: EvaluationAiRetryStatus, attempt_count: int
) -> None:
    dispatch, retry = await _given(status=status, attempt_count=attempt_count)

    await send_service()._record_unaccepted(dispatch.id, _TRANSACTION_ID, 2)

    assert await _state(dispatch) == EvaluationState.AI_PROCESSING
    before = (retry.status, retry.attempt_count, retry.next_action_at)
    await retry.refresh_from_db()
    assert (retry.status, retry.attempt_count, retry.next_action_at) == before
    assert retry.last_outcome is None


async def test_one_error_does_not_stop_others(
    send_service: SendServiceFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _given_ready(next_action_at=datetime.now(UTC) - timedelta(hours=1))
    await _given_ready(transaction_id="enq_second")
    service = send_service()
    sent: list[str] = []

    async def regenerate(_: str, transaction_id: str, *, retry_count: int) -> None:
        # 횟수를 재시도 줄에서 세므로 클라이언트는 스스로 다시 보내지 않는다
        assert retry_count == 0
        sent.append(transaction_id)
        if transaction_id == _TRANSACTION_ID:
            raise RuntimeError("boom")

    monkeypatch.setattr(service.innerpink_client, "regenerate_evaluation", regenerate)

    await service.run_cycle(datetime.now(UTC))

    # 시각이 이른 것부터
    assert sent == [_TRANSACTION_ID, "enq_second"]
