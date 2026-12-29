from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    SmallCheckupCriteria,
)
from app.enums.checkup_results import DispatchStateType, EvaluationSendStatus


class EvaluationDetailRepository:
    """유소견 상세에 쓰는 값을 읽는다. 쓰지 않는다."""

    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """검진 결과의 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result__center")

    async def find_latest_state_log(self, dispatch_id: int) -> CheckupResultDispatchStateLog | None:
        """유소견 상태 이력의 가장 나중 줄."""
        return (
            await CheckupResultDispatchStateLog.filter(
                dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
            )
            .order_by("-id")
            .first()
        )

    async def find_managed_evaluations(self, dispatch_id: int) -> list[CheckupResultEvaluation]:
        """유소견 판정 대상 검사의 판정. 판정하지 못한 검사도 넣는다.

        소분류와 그 분류를 함께 읽는다.
        """
        return (
            await CheckupResultEvaluation.filter(
                dispatch_id=dispatch_id, small_checkup__is_evaluation_use=True
            )
            .select_related("small_checkup__middle_checkup", "small_checkup__large_checkup")
            .order_by("id")
        )

    async def exists_target_detail(self, checkup_result_id: int) -> bool:
        """검진 결과에 유소견 판정 대상 검사가 있는지."""
        return await CheckupResultDetail.filter(
            checkup_result_id=checkup_result_id, small_checkup__is_evaluation_use=True
        ).exists()

    async def find_states(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationState]:
        """소분류 번호 → 검사별 상태. 검토한 사람을 함께 읽는다."""
        states = await CheckupResultEvaluationState.filter(dispatch_id=dispatch_id).select_related(
            "reviewed_by"
        )
        return {state.small_checkup_id: state for state in states}

    async def find_guides(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationGuide]:
        """소분류 번호 → 확정한 안내. 고친 사람을 함께 읽는다."""
        guides = await CheckupResultEvaluationGuide.filter(dispatch_id=dispatch_id).select_related(
            "updated_by"
        )
        return {guide.small_checkup_id: guide for guide in guides}

    async def find_followups(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationFollowup]:
        """소분류 번호 → 확정한 추적 설정."""
        followups = await CheckupResultEvaluationFollowup.filter(dispatch_id=dispatch_id)
        return {followup.small_checkup_id: followup for followup in followups}

    async def find_doctor_notes(self, dispatch_id: int) -> dict[int, str]:
        """소분류 번호 → 의료진 소견."""
        return dict(
            await CheckupResultEvaluationDoctorNote.filter(dispatch_id=dispatch_id).values_list(
                "small_checkup_id", "doctor_note"
            )
        )

    async def find_claimed_small_checkup_ids(self, dispatch_id: int) -> set[int]:
        """발송하려고 집었고 결과가 아직 없는 예약이 있는 검사. 다시 분류하기 전의 예약도 본다."""
        rows = await CheckupResultEvaluationSendSchedule.filter(
            dispatch_id=dispatch_id,
            status=EvaluationSendStatus.RESERVED,
            claimed_at__isnull=False,
        ).only("id", "small_checkup_id")
        return {row.small_checkup_id for row in rows}

    async def find_result_criteria(
        self, checkup_result_id: int, small_checkup_ids: list[int]
    ) -> dict[int, SmallCheckupCriteria]:
        """소분류 번호 → 결과 값을 저장할 때 연결한 해석 기준. 연결한 기준이 없는 검사는 빠진다."""
        details = (
            await CheckupResultDetail.filter(
                checkup_result_id=checkup_result_id,
                small_checkup_id__in=small_checkup_ids,
                small_checkup_criteria_id__isnull=False,
            )
            .select_related("small_checkup_criteria")
            .order_by("id")
        )
        return {
            detail.small_checkup_id: detail.small_checkup_criteria
            for detail in details
            if detail.small_checkup_id is not None and detail.small_checkup_criteria is not None
        }
