from datetime import UTC, date, datetime
from typing import Any

from tortoise.expressions import Q, RawSQL
from tortoise.queryset import QuerySet

from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    Notification,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
)

# 같은 검사항목에 뒤에 만든 예약 줄이 있는가
_SUPERSEDED_SQL = (
    "EXISTS (SELECT 1 FROM `checkup_result_evaluation_send_schedules` AS `later`"
    " WHERE `later`.`dispatch_id` = `checkup_result_evaluation_send_schedules`.`dispatch_id`"
    " AND `later`.`small_checkup_id`"
    " = `checkup_result_evaluation_send_schedules`.`small_checkup_id`"
    " AND `later`.`id` > `checkup_result_evaluation_send_schedules`.`id`)"
)


class EvaluationRepository:
    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """검진 결과의 진행 상태. 센터 범위를 볼 수 있게 검진 결과를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result")

    async def find_dispatch_for_update(
        self, checkup_result_id: int
    ) -> CheckupResultDispatch | None:
        """유소견 상태를 바꾸기 전에 진행 상태와 검진 결과를 잠그고 읽는다 (트랜잭션 안)."""
        return (
            await CheckupResultDispatch.select_for_update()
            .select_related("checkup_result__center")
            .get_or_none(checkup_result_id=checkup_result_id)
        )

    async def update_evaluation_level(self, evaluation_id: int, level: EvaluationLevel) -> None:
        """판정 등급만 고친다. 결과 값·참고치는 고치지 않는다."""
        await CheckupResultEvaluation.filter(id=evaluation_id).update(
            level=level, updated_at=datetime.now(UTC)
        )

    async def confirm_evaluation(self, dispatch_id: int, account_id: int) -> None:
        """검토 확정. 확정한 계정이 작성자가 되고 유소견 수정 시각을 채운다.

        트랜잭션 안에서 부른다. 이력은 change_evaluation_state 처럼 함께 남긴다.
        """
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            evaluation_state=EvaluationState.AI_CONFIRM,
            account_id=account_id,
            evaluation_edited_at=datetime.now(UTC),
        )
        await self._create_state_log(dispatch_id, EvaluationState.AI_CONFIRM, account_id)

    async def change_evaluation_state(
        self, dispatch_id: int, state: EvaluationState, account_id: int | None
    ) -> None:
        """유소견 상태를 바꾸고 이력 한 줄을 남긴다. 변경자가 없으면 시스템이다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(evaluation_state=state)
        await self._create_state_log(dispatch_id, state, account_id)

    async def _create_state_log(
        self, dispatch_id: int, state: EvaluationState, account_id: int | None
    ) -> None:
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id,
            account_id=account_id,
            state_type=DispatchStateType.EVALUATION,
            state=state,
        )

    async def find_latest_evaluation_state_log(
        self, dispatch_id: int
    ) -> CheckupResultDispatchStateLog | None:
        """유소견 상태 이력의 가장 나중 줄."""
        return (
            await CheckupResultDispatchStateLog.filter(
                dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
            )
            .order_by("-id")
            .first()
        )

    async def find_judged_evaluations(
        self, dispatch_ids: list[int]
    ) -> list[CheckupResultEvaluation]:
        """진행 상태들의 판정 결과 가운데 AI 가 판정한 것. 소분류와 그 분류를 함께 읽는다.

        판정하지 못한 항목(등급 없음)은 AI 응답에 없었던 것처럼 뺀다.
        """
        if not dispatch_ids:
            return []
        return (
            await CheckupResultEvaluation.filter(dispatch_id__in=dispatch_ids, level__isnull=False)
            .select_related("small_checkup__middle_checkup", "small_checkup__large_checkup")
            .order_by("id")
        )

    async def find_judged_evaluation(
        self, dispatch_id: int, evaluation_id: int
    ) -> CheckupResultEvaluation | None:
        """그 진행 상태에서 AI 가 판정한 판정 하나. 다른 결과의 번호나 옛 번호면 None."""
        return await CheckupResultEvaluation.get_or_none(
            id=evaluation_id, dispatch_id=dispatch_id, level__isnull=False
        ).select_related("small_checkup")

    async def get_latest_send_schedule(
        self, dispatch_id: int, small_checkup_id: int
    ) -> CheckupResultEvaluationSendSchedule | None:
        """검사항목의 가장 나중 예약 줄. 그 줄이 항목의 지금 발송 상태다. 없으면 None."""
        return (
            await CheckupResultEvaluationSendSchedule.filter(
                dispatch_id=dispatch_id, small_checkup_id=small_checkup_id
            )
            .order_by("-id")
            .first()
        )

    async def create_send_schedule(
        self, dispatch_id: int, small_checkup_id: int, send_date: date, account_id: int | None
    ) -> CheckupResultEvaluationSendSchedule:
        """새 예약 줄을 만든다. 예약 중인 줄이 있으면 먼저 취소하고 부른다.

        계정이 없으면 시스템이 만든 줄이다.
        한 줄이 예약 한 번이고 쌓인 줄이 곧 발송 이력이라, 날짜를 바꿔도 줄을 고치지 않는다.
        """
        return await CheckupResultEvaluationSendSchedule.create(
            dispatch_id=dispatch_id,
            small_checkup_id=small_checkup_id,
            account_id=account_id,
            send_date=send_date,
            status=EvaluationSendStatus.RESERVED,
        )

    async def find_notification(self, msg_type: str, send_type: str) -> Notification | None:
        """알림 메시지 한 행. 여럿이면 마지막에 넣은 행.

        템플릿을 바꿔 새 행을 넣으면 그 행을 쓴다.
        """
        return (
            await Notification.filter(msg_type=msg_type, send_type=send_type)
            .order_by("-id")
            .first()
        )

    async def find_due_send_schedules(
        self, oldest: date, latest: date
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """발송일이 이 기간(양끝 포함)이고 아직 집지 않은 예약 줄. 먼저 만든 줄부터."""
        return await CheckupResultEvaluationSendSchedule.filter(
            status=EvaluationSendStatus.RESERVED,
            claimed_at__isnull=True,
            send_date__gte=oldest,
            send_date__lte=latest,
        ).order_by("id")

    async def claim_send_schedule(self, schedule_id: int, claimed_at: datetime) -> bool:
        """예약 줄을 집는다. 다른 서버가 먼저 집었거나 그사이 취소됐으면 False.

        조건을 UPDATE 에 함께 걸어 여러 서버가 함께 돌아도 하나만 집는다. updated_at 은 상세의
        "상태가 바뀐 시각"이라 건드리지 않는다.
        """
        updated = await CheckupResultEvaluationSendSchedule.filter(
            id=schedule_id, status=EvaluationSendStatus.RESERVED, claimed_at__isnull=True
        ).update(claimed_at=claimed_at)
        return updated > 0

    async def get_send_schedule(self, schedule_id: int) -> CheckupResultEvaluationSendSchedule:
        """예약 줄 하나. 알림톡 값에 쓰는 진행 상태·검진 결과·센터·소분류를 함께 읽는다."""
        return await CheckupResultEvaluationSendSchedule.get(id=schedule_id).select_related(
            "dispatch__checkup_result__center", "small_checkup"
        )

    async def mark_send_schedule_registered(
        self, schedule_id: int, registered_at: datetime
    ) -> None:
        """메시지허브에 넣은 시각을 남긴다. 상태는 발송예약 그대로다."""
        await CheckupResultEvaluationSendSchedule.filter(id=schedule_id).update(
            msghub_registered_at=registered_at
        )

    async def find_unconfirmed_send_schedules(
        self, claimed_before: datetime
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """이 시각 전에 집었는데 메시지허브에 들어갔는지 모르는 예약 줄."""
        return (
            await CheckupResultEvaluationSendSchedule.filter(
                status=EvaluationSendStatus.RESERVED,
                claimed_at__lt=claimed_before,
                msghub_registered_at__isnull=True,
            )
            .select_related("dispatch")
            .order_by("id")
        )

    async def finish_send_schedule(self, schedule_id: int, status: EvaluationSendStatus) -> bool:
        """예약 중인 줄을 발송 결과로 끝낸다. 그사이 취소·변경된 줄은 건드리지 않는다 (False)."""
        updated = await CheckupResultEvaluationSendSchedule.filter(
            id=schedule_id, status=EvaluationSendStatus.RESERVED
        ).update(status=status, updated_at=datetime.now(UTC))
        return updated > 0

    async def cancel_send_schedule(self, schedule_id: int) -> bool:
        """예약 줄을 취소로 끝낸다. updated_at 이 곧 취소 시각이다.

        아직 집지 않은 예약과 다시 시도할 실패만 취소한다. 조건을 UPDATE 에 함께 걸어,
        그사이 집은 예약은 건드리지 않는다 (False).
        """
        updated = await _unsent_schedules(id=schedule_id).update(
            status=EvaluationSendStatus.CANCEL, updated_at=datetime.now(UTC)
        )
        return updated > 0

    async def exists_claimed_send_schedule(self, dispatch_id: int) -> bool:
        """메시지허브에 넣으려고 집었는데 발송 결과를 아직 모르는 예약이 있는지."""
        return await CheckupResultEvaluationSendSchedule.filter(
            dispatch_id=dispatch_id,
            status=EvaluationSendStatus.RESERVED,
            claimed_at__isnull=False,
        ).exists()

    async def expire_send_schedule(self, schedule_id: int) -> bool:
        """기한 안에 넣지 못한 줄을 발송실패로 끝낸다. 그사이 집었거나 끝난 줄이면 False."""
        updated = await _unsent_schedules(id=schedule_id).update(
            status=EvaluationSendStatus.FAIL, updated_at=datetime.now(UTC)
        )
        return updated > 0

    async def restore_send_schedule(self, schedule_id: int, registered_at: datetime) -> bool:
        """넣지 못한 줄이 메시지허브에 들어가 있으면 넣은 예약으로 되돌린다. 결과는 따로 읽는다."""
        updated = await _unsent_schedules(id=schedule_id).update(
            status=EvaluationSendStatus.RESERVED,
            claimed_at=registered_at,
            msghub_registered_at=registered_at,
            updated_at=datetime.now(UTC),
        )
        return updated > 0

    async def find_retryable_send_schedules(
        self, oldest: date, failed_before: datetime
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """발송일이 oldest 부터이고 이 시각 전에 넣지 못한 줄. 항목의 지금 상태인 줄만 본다."""
        return (
            await _latest_only(CheckupResultEvaluationSendSchedule.all())
            .filter(
                status=EvaluationSendStatus.FAIL_RETRY,
                send_date__gte=oldest,
                updated_at__lt=failed_before,
            )
            .select_related("dispatch")
            .order_by("id")
        )

    async def find_expired_send_schedules(
        self, oldest: date
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """발송일이 oldest 보다 앞인데 넣지 못한 줄. 항목의 지금 상태인 줄만 본다."""
        return (
            await _latest_only(_unsent_schedules(send_date__lt=oldest))
            .select_related("dispatch")
            .order_by("id")
        )

    async def find_registered_send_schedules(self) -> list[CheckupResultEvaluationSendSchedule]:
        """메시지허브에 넣고 결과를 기다리는 예약 줄."""
        return (
            await CheckupResultEvaluationSendSchedule.filter(
                status=EvaluationSendStatus.RESERVED, msghub_registered_at__isnull=False
            )
            .select_related("dispatch")
            .order_by("id")
        )

    async def mark_evaluation_edited(self, dispatch_id: int) -> None:
        """발송일을 바꾼 시각을 유소견 수정 시각에 남긴다. 작성자는 바꾸지 않는다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            evaluation_edited_at=datetime.now(UTC)
        )

    async def find_send_schedules_with_registrant(
        self, dispatch_id: int
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """발송 예약 줄을 소분류·등록한 사람과 함께 읽는다. 먼저 만든 줄부터."""
        return (
            await CheckupResultEvaluationSendSchedule.filter(dispatch_id=dispatch_id)
            .select_related("small_checkup", "account")
            .order_by("id")
        )

    async def find_send_schedules(
        self, dispatch_ids: list[int]
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """진행 상태들의 발송 예약 줄. 먼저 만든 줄부터 (뒤 줄이 검사항목의 지금 상태)."""
        if not dispatch_ids:
            return []
        return await CheckupResultEvaluationSendSchedule.filter(
            dispatch_id__in=dispatch_ids
        ).order_by("id")


def _unsent_schedules(**conditions: Any) -> QuerySet[CheckupResultEvaluationSendSchedule]:
    """메시지허브에 넣지 않은 줄. 아직 집지 않은 예약과 다시 시도할 실패다."""
    return CheckupResultEvaluationSendSchedule.filter(
        Q(status=EvaluationSendStatus.RESERVED, claimed_at__isnull=True)
        | Q(status=EvaluationSendStatus.FAIL_RETRY),
        **conditions,
    )


def _latest_only(
    queryset: QuerySet[CheckupResultEvaluationSendSchedule],
) -> QuerySet[CheckupResultEvaluationSendSchedule]:
    """검사항목마다 가장 나중 줄만 남긴다. 뒤에 새 예약이 생긴 줄은 이력이라 뺀다."""
    return queryset.annotate(is_superseded=RawSQL(_SUPERSEDED_SQL)).filter(is_superseded=0)
