"""AI 가 판정하지 못했거나 처리에 실패한 유소견 요청을 다시 보낸다.

EvaluationAiRetryService 는 요청과 응답을 기록하며 다시 보낼지 정한다.
EvaluationAiRetrySendService 는 시각이 된 요청을 다시 보낸다.
다시 보내기로 한 요청은 끝날 때까지 유소견 상태가 분류중이다.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from loguru import logger
from tortoise.transactions import in_transaction

from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupResultDispatch, EvaluationAiRetry
from app.enums.checkup_results import CLASSIFYING_EVALUATION_STATES
from app.enums.evaluation_ai_retries import (
    EvaluationAiRetryOutcome,
    EvaluationAiRetryStatus,
    EvaluationAiRetryStopReason,
)
from app.evaluation_ai_retries.repository import EvaluationAiRetryRepository
from app.evaluation_classifications.schemas import FAIL_REASON_AI_UNRESOLVED
from app.evaluation_classifications.service import EvaluationClassificationService
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkRequestError

# 최초 요청에서 이 시간이 지나면 더 보내지 않는다
RETRY_PERIOD = timedelta(hours=48)
# 최초 요청을 포함한 횟수
MAX_ATTEMPT_COUNT = 10
MAX_UNRESOLVED_COUNT = 3
_UNRESOLVED_DELAY = timedelta(minutes=30)
# 처리 실패는 보낸 횟수마다 두 배씩 늦춘다
_FAILED_BASE_DELAY = timedelta(minutes=10)
_FAILED_MAX_DELAY = timedelta(hours=8)


class EvaluationAiRetryService:
    """진행 상태를 잠근 트랜잭션 안에서 부른다."""

    def __init__(self, repository: EvaluationAiRetryRepository, *, is_enabled: bool) -> None:
        self.repository = repository
        self.is_enabled = is_enabled

    async def start(self, dispatch_id: int, transaction_id: str) -> None:
        """AI 서버에 보낼 최초 요청을 기록한다. 설정이 꺼져 있으면 기록하지 않는다."""
        if self.is_enabled:
            await self.repository.create_retry(
                dispatch_id, transaction_id, datetime.now(UTC) + RETRY_PERIOD
            )

    async def has_response(self, transaction_id: str) -> bool:
        """이 요청의 응답을 이미 받아 기록했는지."""
        retry = await self.repository.find_retry(transaction_id)
        return retry is not None and retry.last_outcome is not None

    async def record_response(
        self,
        dispatch: CheckupResultDispatch,
        transaction_id: str | None,
        outcome: EvaluationAiRetryOutcome,
    ) -> bool:
        """콜백으로 온 응답을 기록하고, 다시 요청할지 돌려준다.

        True 면 부른 쪽은 분류를 끝내지 않고 분류중으로 둔다. 최신 요청의 콜백에만 부른다.
        """
        if transaction_id is None or dispatch.evaluation_state not in CLASSIFYING_EVALUATION_STATES:
            return False
        retry = await self.repository.find_retry_for_update(transaction_id)
        if retry is None or retry.status == EvaluationAiRetryStatus.DONE:
            return False
        # 다음 요청을 기다리는 중이면 이미 센 응답이 또 온 것일 수 있어 횟수를 올리지 않는다
        if retry.status == EvaluationAiRetryStatus.READY and outcome in (
            EvaluationAiRetryOutcome.AI_UNRESOLVED,
            EvaluationAiRetryOutcome.PROCESSING_FAILED,
        ):
            return True
        return await self._record_outcome(retry, outcome)

    async def claim(
        self, transaction_id: str, now: datetime, *, is_current: bool
    ) -> EvaluationAiRetry | None:
        """시각이 된 요청을 집는다. 더 보내지 않을 요청은 끝낸다.

        보낼 것이면 횟수를 올리고 응답을 기다리는 단계로 바꾼다. 끝냈으면 status 가 DONE 이다.
        다른 서버나 콜백이 먼저 처리해 할 일이 없으면 None. is_current 는 이 요청으로 아직
        분류하는 중인지다.
        """
        retry = await self.repository.find_retry_for_update(transaction_id)
        if retry is None or retry.next_action_at is None:
            return None
        is_closing = retry.status == EvaluationAiRetryStatus.READY and not self.is_enabled
        if retry.next_action_at > now and not is_closing:
            return None
        stop_reason = self._find_stop_reason(retry, now, is_current=is_current)
        if stop_reason is not None:
            await self._change_next_step(retry, stop_reason)
            return retry
        retry.status = EvaluationAiRetryStatus.WAITING
        retry.attempt_count += 1
        retry.next_action_at = retry.deadline_at
        await self.repository.save_retry(retry)
        return retry

    async def record_unaccepted(self, transaction_id: str, attempt_count: int) -> bool:
        """AI 서버가 받지 않은 요청을 처리 실패로 기록한다. 이제 분류를 끝내야 하면 True.

        그사이 콜백이 처리했으면 그대로 둔다.
        """
        retry = await self.repository.find_retry_for_update(transaction_id)
        if (
            retry is None
            or retry.status != EvaluationAiRetryStatus.WAITING
            or retry.attempt_count != attempt_count
        ):
            return False
        return not await self._record_outcome(retry, EvaluationAiRetryOutcome.PROCESSING_FAILED)

    def _find_stop_reason(
        self, retry: EvaluationAiRetry, now: datetime, *, is_current: bool
    ) -> EvaluationAiRetryStopReason | None:
        if not is_current:
            return EvaluationAiRetryStopReason.SUPERSEDED
        if retry.deadline_at <= now:
            return EvaluationAiRetryStopReason.DEADLINE
        if not self.is_enabled:
            return EvaluationAiRetryStopReason.DISABLED
        return None

    async def _record_outcome(
        self, retry: EvaluationAiRetry, outcome: EvaluationAiRetryOutcome
    ) -> bool:
        """응답 하나를 세고 다음 할 일을 정한다. 다시 요청하면 True."""
        if outcome == EvaluationAiRetryOutcome.AI_UNRESOLVED:
            retry.unresolved_count += 1
        next_step = find_next_step(
            outcome,
            attempt_count=retry.attempt_count,
            unresolved_count=retry.unresolved_count,
            now=datetime.now(UTC),
            deadline_at=retry.deadline_at,
        )
        if isinstance(next_step, datetime) and not self.is_enabled:
            next_step = EvaluationAiRetryStopReason.DISABLED
        retry.last_outcome = outcome
        await self._change_next_step(retry, next_step)
        return isinstance(next_step, datetime)

    async def _change_next_step(
        self, retry: EvaluationAiRetry, next_step: datetime | EvaluationAiRetryStopReason
    ) -> None:
        """다음 요청 시각이면 기다리는 단계로, 끝낼 까닭이면 끝난 단계로 바꾼다."""
        if isinstance(next_step, datetime):
            retry.status = EvaluationAiRetryStatus.READY
            retry.next_action_at = next_step
        else:
            retry.status = EvaluationAiRetryStatus.DONE
            retry.next_action_at = None
            retry.stop_reason = next_step
        await self.repository.save_retry(retry)
        logger.info(
            "evaluation_ai_retry_changed",
            retry_id=retry.id,
            status=retry.status,
            attempt_count=retry.attempt_count,
            last_outcome=retry.last_outcome,
            stop_reason=retry.stop_reason,
        )


class EvaluationAiRetrySendService:
    """시각이 된 요청을 다시 보내는 작업.

    여러 서버가 함께 돌아도 줄을 잠그고 집어 한 번만 보낸다. 설정을 꺼도 남은 요청을 끝내므로, 남은
    줄이 없어질 때까지 작업을 멈추지 않는다.
    """

    def __init__(
        self,
        repository: EvaluationAiRetryRepository,
        retry_service: EvaluationAiRetryService,
        classification_service: EvaluationClassificationService,
        innerpink_client: InnerpinkClient,
    ) -> None:
        self.repository = repository
        self.retry_service = retry_service
        self.classification_service = classification_service
        self.innerpink_client = innerpink_client

    async def run_cycle(self, now: datetime) -> None:
        """시각이 된 요청을 하나씩 처리한다. 한 건의 오류가 나머지를 막지 않는다."""
        for retry in await self.repository.find_due_retries(
            now, includes_all_ready=not self.retry_service.is_enabled
        ):
            try:
                await self._process(retry.dispatch_id, retry.transaction_id)
            except Exception:
                logger.opt(exception=True).error("evaluation_ai_retry_failed", retry_id=retry.id)

    async def _process(self, dispatch_id: int, transaction_id: str) -> None:
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.get_dispatch_for_update(dispatch_id)
            is_current = _is_current(dispatch, transaction_id)
            retry = await self.retry_service.claim(
                transaction_id, datetime.now(UTC), is_current=is_current
            )
            if retry is None:
                return
            if retry.status == EvaluationAiRetryStatus.DONE:
                if is_current:
                    await self.classification_service.finish_failed(dispatch)
                return
        result_key = await self.repository.get_result_key(dispatch_id)
        try:
            # 횟수를 여기서 세므로 클라이언트가 스스로 다시 보내지 않게 한다
            await self.innerpink_client.regenerate_evaluation(
                result_key, transaction_id, retry_count=0
            )
        except InnerpinkRequestError as error:
            # 받았을 수 있으면 콜백을 기다린다. 오지 않으면 기한이 끝낸다
            if error.is_unaccepted:
                await self._record_unaccepted(dispatch_id, transaction_id, retry.attempt_count)

    async def _record_unaccepted(
        self, dispatch_id: int, transaction_id: str, attempt_count: int
    ) -> None:
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.get_dispatch_for_update(dispatch_id)
            if _is_current(dispatch, transaction_id) and await self.retry_service.record_unaccepted(
                transaction_id, attempt_count
            ):
                await self.classification_service.finish_failed(dispatch)


def classify_outcome(fail_reasons: Iterable[str | None]) -> EvaluationAiRetryOutcome:
    """판정 대상 검사의 실패 사유로 응답의 결과를 정한다. 판정한 검사의 사유는 None 이다."""
    reasons = {reason for reason in fail_reasons if reason is not None}
    if FAIL_REASON_AI_UNRESOLVED in reasons:
        return EvaluationAiRetryOutcome.AI_UNRESOLVED
    return EvaluationAiRetryOutcome.OUT_OF_RANGE if reasons else EvaluationAiRetryOutcome.SUCCESS


def find_next_step(
    outcome: EvaluationAiRetryOutcome,
    *,
    attempt_count: int,
    unresolved_count: int,
    now: datetime,
    deadline_at: datetime,
) -> datetime | EvaluationAiRetryStopReason:
    """다음 요청 시각이나 끝낼 까닭. 두 횟수는 이번 응답까지 센 값이다."""
    if outcome == EvaluationAiRetryOutcome.AI_UNRESOLVED:
        is_exhausted = unresolved_count >= MAX_UNRESOLVED_COUNT
        delay = _UNRESOLVED_DELAY
    elif outcome == EvaluationAiRetryOutcome.PROCESSING_FAILED:
        is_exhausted = False
        delay = min(_FAILED_BASE_DELAY * 2 ** (attempt_count - 1), _FAILED_MAX_DELAY)
    else:
        return EvaluationAiRetryStopReason.COMPLETED
    if is_exhausted or attempt_count >= MAX_ATTEMPT_COUNT:
        return EvaluationAiRetryStopReason.LIMIT
    next_attempt_at = now + delay
    if next_attempt_at >= deadline_at:
        return EvaluationAiRetryStopReason.DEADLINE
    return next_attempt_at


def _is_current(dispatch: CheckupResultDispatch, transaction_id: str) -> bool:
    """이 요청으로 아직 분류하는 중인지."""
    return (
        dispatch.evaluation_state in CLASSIFYING_EVALUATION_STATES
        and dispatch.evaluation_transaction_id == transaction_id
    )
