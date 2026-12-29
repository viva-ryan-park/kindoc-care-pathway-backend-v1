from datetime import datetime

from tortoise.expressions import Q

from app.db.models import CheckupResultDispatch, EvaluationAiRetry
from app.enums.evaluation_ai_retries import EvaluationAiRetryStatus


class EvaluationAiRetryRepository:
    async def create_retry(
        self, dispatch_id: int, transaction_id: str, deadline_at: datetime
    ) -> None:
        """방금 만든 최초 요청 한 줄. 응답을 기다리는 단계로 시작한다."""
        await EvaluationAiRetry.create(
            dispatch_id=dispatch_id,
            transaction_id=transaction_id,
            status=EvaluationAiRetryStatus.WAITING,
            attempt_count=1,
            deadline_at=deadline_at,
            next_action_at=deadline_at,
        )

    async def find_retry(self, transaction_id: str) -> EvaluationAiRetry | None:
        return await EvaluationAiRetry.get_or_none(transaction_id=transaction_id)

    async def find_retry_for_update(self, transaction_id: str) -> EvaluationAiRetry | None:
        """잠그고 읽는다. 진행 상태를 먼저 잠근 트랜잭션 안에서 부른다."""
        return await EvaluationAiRetry.select_for_update().get_or_none(
            transaction_id=transaction_id
        )

    async def find_due_retries(
        self, now: datetime, *, includes_all_ready: bool
    ) -> list[EvaluationAiRetry]:
        """시각이 된 줄. includes_all_ready 면 다음 요청을 기다리는 줄은 시각을 보지 않는다."""
        due = Q(
            status__in=[EvaluationAiRetryStatus.READY, EvaluationAiRetryStatus.WAITING],
            next_action_at__lte=now,
        )
        if includes_all_ready:
            due |= Q(status=EvaluationAiRetryStatus.READY)
        return await EvaluationAiRetry.filter(due).order_by("next_action_at", "id")

    async def save_retry(self, retry: EvaluationAiRetry) -> None:
        await retry.save()

    async def get_dispatch_for_update(self, dispatch_id: int) -> CheckupResultDispatch:
        """진행 상태를 잠그고 읽는다. 트랜잭션 안에서 부른다."""
        return await CheckupResultDispatch.select_for_update().get(id=dispatch_id)

    async def get_result_key(self, dispatch_id: int) -> str:
        """AI 서버에 보내는 검진 결과 키."""
        dispatch = await CheckupResultDispatch.get(id=dispatch_id).select_related("checkup_result")
        return dispatch.checkup_result.result_key
