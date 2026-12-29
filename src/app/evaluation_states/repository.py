from datetime import UTC, datetime

from tortoise.functions import Max

from app.db.models import (
    CheckupResultEvaluation,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
)
from app.enums.checkup_results import (
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
)
from app.evaluation_states.schemas import EvaluationEventData, EvaluationSendFields


class EvaluationStateRepository:
    async def find_states(self, dispatch_id: int) -> list[CheckupResultEvaluationState]:
        """검사별 상태 줄. 넣은 순서."""
        return await CheckupResultEvaluationState.filter(dispatch_id=dispatch_id).order_by("id")

    async def exists_confirmed_state(self, dispatch_id: int) -> bool:
        """검토한 검사가 하나라도 있는지."""
        return await CheckupResultEvaluationState.filter(
            dispatch_id=dispatch_id, review_status=EvaluationReviewStatus.CONFIRMED
        ).exists()

    async def reset_states(self, dispatch_id: int, small_checkup_ids: list[int]) -> None:
        """검사별 상태를 검토 전으로 되돌린다. 발송 차수와 마지막으로 보낸 등급은 남긴다.

        이번 판정에 없는 검사의 줄은 지운다. 트랜잭션 안에서 부른다.
        """
        states = CheckupResultEvaluationState.filter(dispatch_id=dispatch_id)
        if small_checkup_ids:
            await states.exclude(small_checkup_id__in=small_checkup_ids).delete()
        else:
            await states.delete()
        await states.update(
            review_status=EvaluationReviewStatus.PENDING,
            reviewed_at=None,
            reviewed_by_id=None,
            send_status=EvaluationItemSendStatus.NONE,
            send_date=None,
            cancel_reason=None,
            updated_at=datetime.now(UTC),
        )

    async def mark_reviewed(
        self, dispatch_id: int, small_checkup_ids: list[int], account_id: int
    ) -> None:
        """검사들을 검토 완료로 바꾼다. 이미 검토한 검사도 검토한 사람과 시각을 바꾼다."""
        now = datetime.now(UTC)
        await CheckupResultEvaluationState.filter(
            dispatch_id=dispatch_id, small_checkup_id__in=small_checkup_ids
        ).update(
            review_status=EvaluationReviewStatus.CONFIRMED,
            reviewed_at=now,
            reviewed_by_id=account_id,
            updated_at=now,
        )

    async def create_states(self, states: list[CheckupResultEvaluationState]) -> None:
        await CheckupResultEvaluationState.bulk_create(states)

    async def update_send_fields(self, state_id: int, fields: EvaluationSendFields) -> None:
        await CheckupResultEvaluationState.filter(id=state_id).update(
            send_status=fields.send_status,
            send_date=fields.send_date,
            send_round=fields.send_round,
            sent_level=fields.sent_level,
            cancel_reason=fields.cancel_reason,
            updated_at=datetime.now(UTC),
        )

    async def create_events(
        self, dispatch_id: int, request_id: str, events: list[EvaluationEventData]
    ) -> None:
        """이벤트를 더한다. 한 번에 넣은 줄은 요청 번호가 같다."""
        await CheckupResultEvaluationEvent.bulk_create(
            [
                CheckupResultEvaluationEvent(
                    dispatch_id=dispatch_id,
                    small_checkup_id=event.small_checkup_id,
                    event_type=event.event_type,
                    account_id=event.account_id,
                    request_id=request_id,
                    detail=event.detail,
                )
                for event in events
            ]
        )

    async def find_latest_event(
        self, dispatch_id: int, event_types: list[EvaluationEventType]
    ) -> CheckupResultEvaluationEvent | None:
        """이 종류들 가운데 가장 나중 이벤트."""
        return (
            await CheckupResultEvaluationEvent.filter(
                dispatch_id=dispatch_id, event_type__in=event_types
            )
            .order_by("-id")
            .first()
        )

    async def find_latest_events(
        self, dispatch_ids: list[int], event_types: list[EvaluationEventType]
    ) -> list[CheckupResultEvaluationEvent]:
        """진행 상태마다 이 종류들 가운데 가장 나중 이벤트."""
        if not dispatch_ids:
            return []
        rows = (
            await CheckupResultEvaluationEvent.filter(
                dispatch_id__in=dispatch_ids, event_type__in=event_types
            )
            .annotate(latest_id=Max("id"))
            .group_by("dispatch_id")
            .values_list("latest_id", "dispatch_id")
        )
        return await CheckupResultEvaluationEvent.filter(
            id__in=[latest_id for latest_id, _ in rows]
        )

    async def find_send_schedules(
        self, dispatch_id: int
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """발송 예약 줄. 먼저 만든 줄부터."""
        return await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch_id).order_by(
            "id"
        )

    async def find_levels(self, dispatch_id: int) -> dict[int, EvaluationLevel | None]:
        """소분류 번호마다 지금 판정 등급."""
        rows = (
            await CheckupResultEvaluation.filter(dispatch_id=dispatch_id)
            .order_by("id")
            .values_list("small_checkup_id", "level")
        )
        return dict(rows)
