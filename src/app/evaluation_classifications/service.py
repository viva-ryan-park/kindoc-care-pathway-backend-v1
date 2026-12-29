"""AI 가 낸 판정을 저장하고 분류를 끝낸다.

모두 진행 상태를 잠근 트랜잭션 안에서 부른다.
"""

from dataclasses import replace

from app.db.models import CheckupResultDispatch
from app.enums.checkup_results import (
    CLASSIFYING_EVALUATION_STATES,
    CONFIRMED_EVALUATION_STATES,
    EvaluationClassifyFailReason,
    EvaluationLevel,
    EvaluationState,
)
from app.evaluation_classifications.repository import EvaluationClassificationRepository
from app.evaluation_classifications.schemas import FAIL_REASON_AI_UNRESOLVED, EvaluationRowData
from app.evaluation_followups.service import EvaluationFollowupService
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.service import EvaluationReservationService


class EvaluationClassificationService:
    def __init__(
        self,
        repository: EvaluationClassificationRepository,
        evaluation_state_service: EvaluationStateService,
        reservation_service: EvaluationReservationService,
        followup_service: EvaluationFollowupService,
    ) -> None:
        self.repository = repository
        self.evaluation_state_service = evaluation_state_service
        self.reservation_service = reservation_service
        self.followup_service = followup_service

    async def is_judgment_protected(self, dispatch: CheckupResultDispatch) -> bool:
        """사람이 확정한 검사가 있어 AI 판정으로 덮으면 안 되는지.

        다시 분류하는 중이면 남아 있는 확정은 앞 분류의 것이라 덮는다.
        """
        if dispatch.evaluation_state in CONFIRMED_EVALUATION_STATES:
            return True
        return (
            dispatch.evaluation_state not in CLASSIFYING_EVALUATION_STATES
            and await self.evaluation_state_service.exists_confirmed_state(dispatch.id)
        )

    async def can_reclassify(self, dispatch: CheckupResultDispatch) -> bool:
        """사람이 다시 판정을 요청할 수 있는지.

        - 검토 확정·발송 중·모두 발송이면 안 된다
        - 검사 하나라도 확정했으면 안 된다. 처리 실패로 끝난 건에 남은 확정은 이미 무효라 뺀다
        - 발송 결과를 기다리는 예약이 있으면 안 된다. 이미 나갔을 수 있다
        """
        if dispatch.evaluation_state in CONFIRMED_EVALUATION_STATES:
            return False
        is_partly_confirmable = dispatch.evaluation_state == EvaluationState.AI_SUCCESS or (
            dispatch.evaluation_state == EvaluationState.AI_FAILURE
            and await self.evaluation_state_service.is_all_unresolved(dispatch.id)
        )
        if is_partly_confirmable and await self.evaluation_state_service.exists_confirmed_state(
            dispatch.id
        ):
            return False
        return not await self.reservation_service.exists_unconfirmed_send(dispatch.id)

    async def change_state(
        self, dispatch: CheckupResultDispatch, state: EvaluationState, account_id: int | None
    ) -> None:
        """유소견 상태를 바꾸고 이력을 남긴다. 변경자가 없으면 시스템이다."""
        await self.repository.update_evaluation_state(dispatch.id, state)
        await self.repository.create_evaluation_state_log(dispatch.id, state, account_id)
        dispatch.evaluation_state = state

    async def find_cancellable_schedule_ids(self, dispatch_id: int) -> list[int]:
        """앞 판정으로 잡은 예약 가운데 아직 보내지 않은 것."""
        return await self.reservation_service.find_cancellable_schedule_ids(dispatch_id)

    async def cancel_schedules(
        self, dispatch_id: int, schedule_ids: list[int], account_id: int | None
    ) -> None:
        """다시 분류하느라 이 예약들을 취소한다. 계정이 없으면 시스템 처리다."""
        await self.reservation_service.cancel_outdated_schedules(
            dispatch_id, schedule_ids, account_id
        )

    async def cancel_reservations(self, dispatch_id: int) -> None:
        """앞 판정으로 잡은 예약을 시스템이 모두 취소한다."""
        schedule_ids = await self.find_cancellable_schedule_ids(dispatch_id)
        await self.cancel_schedules(dispatch_id, schedule_ids, None)

    async def save_judgments(
        self, dispatch: CheckupResultDispatch, judgments: list[EvaluationRowData]
    ) -> None:
        """AI 판정을 저장하고 분류를 끝낸다."""
        await self.finish(dispatch, await self.store_judgments(dispatch.id, judgments))

    async def finish(
        self, dispatch: CheckupResultDispatch, managed_rows: list[EvaluationRowData]
    ) -> None:
        """store_judgments 가 돌려준 판정으로 분류를 끝낸다."""
        await self._finish(dispatch, {row.small_checkup_id: row.level for row in managed_rows})

    async def finish_failed(self, dispatch: CheckupResultDispatch) -> None:
        """AI 의 판정을 받지 못한 분류를 끝낸다.

        검사와 값이 그대로면 저장된 판정과 검토·발송 상태를 그대로 쓴다. 값이 달라졌거나 저장된 적이
        없는 검사는 의료진이 직접 분류할 수 있게 분류 보류로 저장한다.
        판정 대상 검사가 없거나 쓸 수 있는 판정이 하나도 없으면 분류실패다.
        """
        await self.cancel_reservations(dispatch.id)
        stored = {
            row.small_checkup_id: row for row in await self.repository.find_evaluations(dispatch.id)
        }
        stored_values = {key: row.origin_value for key, row in stored.items()}
        result_values = await self.repository.find_result_values(dispatch.checkup_result_id)
        managed_ids = await self.repository.find_managed_small_checkup_ids(
            list(stored_values.keys() | result_values.keys())
        )
        current_values: dict[int, str | None] = {
            key: value
            for key, value in result_values.items()
            if key in managed_ids or key in stored_values
        }
        if managed_ids.isdisjoint(current_values):
            await self.evaluation_state_service.record_classify_failed(
                dispatch.id, EvaluationClassifyFailReason.PROCESSING_FAILED
            )
            await self.change_state(dispatch, EvaluationState.AI_FAILURE, None)
            return
        if current_values != stored_values:
            await self.save_judgments(
                dispatch,
                [
                    _to_unresolved_row(key, value, stored.get(key))
                    for key, value in current_values.items()
                ],
            )
            return
        await self._restore(
            dispatch, {key: row.level for key, row in stored.items() if key in managed_ids}
        )

    async def store_judgments(
        self, dispatch_id: int, judgments: list[EvaluationRowData]
    ) -> list[EvaluationRowData]:
        """판정을 앞 판정과 합쳐 저장하고, 판정 대상 검사의 저장한 줄을 돌려준다.

        유소견 상태는 바꾸지 않는다. 분류를 끝내려면 이어서 finish 를 부른다.
        판정 대상이 아닌 검사도 AI 가 보낸 것은 저장한다. 검사별 상태는 만들지 않는다.
        """
        stored = {
            row.small_checkup_id: row for row in await self.repository.find_evaluations(dispatch_id)
        }
        rows = [merge_judgment(stored.get(row.small_checkup_id), row) for row in judgments]
        await self.cancel_reservations(dispatch_id)
        await self.repository.replace_evaluations(dispatch_id, rows)
        managed_ids = await self.repository.find_managed_small_checkup_ids(
            [row.small_checkup_id for row in rows]
        )
        managed_rows = [row for row in rows if row.small_checkup_id in managed_ids]
        # 앞 판정의 검토 완료가 새 판정에 붙지 않게 한다
        await self.evaluation_state_service.reset_states(
            dispatch_id, [row.small_checkup_id for row in managed_rows]
        )
        await self.followup_service.delete_settings(dispatch_id)
        return managed_rows

    async def _finish(
        self, dispatch: CheckupResultDispatch, managed_levels: dict[int, EvaluationLevel | None]
    ) -> None:
        """판정 대상이 모두 판정 실패면 분류실패, 아니면 분류 성공. 대상이 없으면 성공이다."""
        if managed_levels and all(level is None for level in managed_levels.values()):
            await self.evaluation_state_service.record_classify_failed(
                dispatch.id, EvaluationClassifyFailReason.ALL_UNRESOLVED
            )
            await self.change_state(dispatch, EvaluationState.AI_FAILURE, None)
            return
        await self.evaluation_state_service.record_classified(dispatch.id, len(managed_levels))
        await self.change_state(dispatch, EvaluationState.AI_SUCCESS, None)

    async def _restore(
        self, dispatch: CheckupResultDispatch, managed_levels: dict[int, EvaluationLevel | None]
    ) -> None:
        """저장된 판정과 검토 상태에 맞는 유소견 상태로 되돌린다.

        검토한 검사가 있으면 분류 이벤트를 남기지 않는다. 남기면 그 전에 보낸 알림톡을 앞 분류의
        것으로 봐서 발송 상태가 사라진다.
        """
        confirmed_ids = await self.evaluation_state_service.find_confirmed_small_checkup_ids(
            dispatch.id
        )
        has_level = any(level is not None for level in managed_levels.values())
        if confirmed_ids.isdisjoint(managed_levels) or not has_level:
            await self._finish(dispatch, managed_levels)
            return
        if not managed_levels.keys() <= confirmed_ids:
            await self.change_state(dispatch, EvaluationState.AI_SUCCESS, None)
            return
        await self.change_state(dispatch, EvaluationState.AI_CONFIRM, None)
        state = await self.reservation_service.derive_current_state(dispatch.id)
        if state != EvaluationState.AI_CONFIRM:
            await self.change_state(dispatch, state, None)


def merge_judgment(
    stored: EvaluationRowData | None, received: EvaluationRowData
) -> EvaluationRowData:
    """검사 하나에 저장할 판정. 이번에 판정하지 못했고 값이 그대로면 앞 AI 판정을 남긴다.

    값이 달라졌으면 옛 값으로 낸 판정이라 남기지 않는다.
    """
    if (
        stored is None
        or stored.ai_level is None
        or received.fail_reason != FAIL_REASON_AI_UNRESOLVED
        or stored.origin_value != received.origin_value
    ):
        return received
    return replace(stored, level=stored.ai_level)


def _to_unresolved_row(
    small_checkup_id: int, value: str | None, stored: EvaluationRowData | None
) -> EvaluationRowData:
    """판정을 받지 못한 검사 한 줄. 값이 그대로면 앞 실패 사유를 이어 쓴다."""
    fail_reason = (
        stored.fail_reason if stored is not None and stored.origin_value == value else None
    )
    return EvaluationRowData(
        small_checkup_id=small_checkup_id,
        level=None,
        ai_level=None,
        origin_value=value,
        ai_ref_value=None,
        ai_ref_unit=None,
        fail_reason=fail_reason or FAIL_REASON_AI_UNRESOLVED,
    )
