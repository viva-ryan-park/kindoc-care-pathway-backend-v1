from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    SmallCheckup,
)
from app.enums.checkup_results import DispatchStateType, EvaluationState
from app.evaluation_classifications.schemas import EvaluationRowData


class EvaluationClassificationRepository:
    async def find_evaluations(self, dispatch_id: int) -> list[EvaluationRowData]:
        """저장된 판정 결과. 넣은 순서."""
        return [
            EvaluationRowData(
                small_checkup_id=row.small_checkup_id,
                level=row.level,
                ai_level=row.ai_level,
                origin_value=row.origin_value,
                ai_ref_value=row.ai_ref_value,
                ai_ref_unit=row.ai_ref_unit,
                fail_reason=row.fail_reason,
            )
            for row in await CheckupResultEvaluation.filter(dispatch_id=dispatch_id).order_by("id")
        ]

    async def replace_evaluations(
        self, dispatch_id: int, evaluations: list[EvaluationRowData]
    ) -> None:
        """판정 결과를 통째로 바꾼다. 이번 판정에 없는 항목이 남으면 안 된다.

        트랜잭션 안에서 부른다.
        """
        await CheckupResultEvaluation.filter(dispatch_id=dispatch_id).delete()
        await CheckupResultEvaluation.bulk_create(
            [
                CheckupResultEvaluation(
                    dispatch_id=dispatch_id,
                    small_checkup_id=row.small_checkup_id,
                    level=row.level,
                    ai_level=row.ai_level,
                    origin_value=row.origin_value,
                    ai_ref_value=row.ai_ref_value,
                    ai_ref_unit=row.ai_ref_unit,
                    fail_reason=row.fail_reason,
                )
                for row in evaluations
            ]
        )

    async def find_managed_small_checkup_ids(self, small_checkup_ids: list[int]) -> set[int]:
        """이 가운데 유소견 판정 대상인 소분류 번호."""
        if not small_checkup_ids:
            return set()
        small_checkups = await SmallCheckup.filter(
            id__in=small_checkup_ids, is_evaluation_use=True
        ).only("id")
        return {small_checkup.id for small_checkup in small_checkups}

    async def find_result_values(self, checkup_result_id: int) -> dict[int, str]:
        """소분류 번호마다 지금 검진 결과 값."""
        rows = (
            await CheckupResultDetail.filter(
                checkup_result_id=checkup_result_id, small_checkup_id__isnull=False
            )
            .order_by("id")
            .values_list("small_checkup_id", "value")
        )
        return dict(rows)

    async def update_evaluation_state(
        self, dispatch_id: int, evaluation_state: EvaluationState
    ) -> None:
        """유소견 상태만 바꾼다. 관리자 수정 시각은 바꾸지 않는다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(evaluation_state=evaluation_state)

    async def create_evaluation_state_log(
        self, dispatch_id: int, state: EvaluationState, account_id: int | None
    ) -> None:
        """유소견 상태 이력 한 줄. 변경자가 없으면 시스템이다."""
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id,
            account_id=account_id,
            state_type=DispatchStateType.EVALUATION,
            state=state,
        )
