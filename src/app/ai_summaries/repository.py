from dataclasses import dataclass
from datetime import datetime

from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultSummary,
    SmallCheckup,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationState,
    SummaryKind,
    SummaryState,
)


@dataclass(frozen=True)
class EvaluationRowData:
    """판정 결과 한 줄로 저장할 값."""

    small_checkup_id: int
    level: EvaluationLevel | None
    origin_value: str
    ai_ref_value: str | None
    ai_ref_unit: str | None
    fail_reason: str | None


class AiSummaryRepository:
    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """진행 상태 한 줄과 검진 결과·센터를 함께 가져온다. AI 서버에 보낼 본문을 만들 때 쓴다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result__center")

    async def find_details(self, checkup_result_id: int) -> list[CheckupResultDetail]:
        """결과 값을 저장한 순서로. 소분류·대분류·중분류·해석 기준을 함께 가져온다."""
        return (
            await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
            .select_related(
                "small_checkup__large_checkup",
                "small_checkup__middle_checkup",
                "small_checkup_criteria",
            )
            .order_by("id")
        )

    async def get_dispatch_for_update(self, dispatch_id: int) -> CheckupResultDispatch:
        """상태를 바꾸기 전에 진행 상태 한 줄을 잠그고 읽는다. 트랜잭션 안에서 부른다."""
        return await CheckupResultDispatch.select_for_update().get(id=dispatch_id)

    async def find_dispatch_by_result_key_for_update(
        self, result_key: str
    ) -> CheckupResultDispatch | None:
        """콜백을 받을 때 진행 상태 한 줄을 잠그고 읽는다. 트랜잭션 안에서 부른다."""
        return await CheckupResultDispatch.select_for_update().get_or_none(
            checkup_result__result_key=result_key
        )

    async def has_summary(self, dispatch_id: int, kind: SummaryKind) -> bool:
        """그 종류의 소견이 한 줄이라도 있는지."""
        return await CheckupResultSummary.filter(dispatch_id=dispatch_id, status=kind).exists()

    async def create_ai_summary(self, dispatch_id: int, summary: str, kind: SummaryKind) -> None:
        """AI 소견 한 줄을 더한다. 고치지 않고 쌓는다. 쓴 계정은 없다."""
        await CheckupResultSummary.create(dispatch_id=dispatch_id, summary=summary, status=kind)

    async def update_summary_state(self, dispatch_id: int, summary_state: SummaryState) -> None:
        """콜백으로 정한 종합소견 상태. 시스템 처리라 summary_edited_at 은 바꾸지 않는다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(summary_state=summary_state)

    async def update_ai_requested(
        self,
        dispatch_id: int,
        *,
        summary_state: SummaryState,
        transaction_id: str,
        requested_at: datetime,
    ) -> None:
        """AI 서버에 보낸 결과를 남긴다. 시스템 처리라 summary_edited_at 은 바꾸지 않는다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            summary_state=summary_state,
            transaction_id=transaction_id,
            ai_requested_at=requested_at,
        )

    async def update_evaluation_requested(
        self, dispatch_id: int, *, evaluation_state: EvaluationState, transaction_id: str
    ) -> None:
        """AI 서버에 보낸 결과로 유소견 상태와 유소견 요청 번호를 바꾼다.

        시스템 처리라 evaluation_edited_at 은 바꾸지 않는다 (기존과 같음).
        """
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            evaluation_state=evaluation_state, evaluation_transaction_id=transaction_id
        )

    async def update_evaluation_regenerated(
        self, dispatch_id: int, *, transaction_id: str, edited_at: datetime
    ) -> None:
        """관리자가 유소견 재판정을 보냄. 분류중으로 바꾸고 관리자 수정 시각을 남긴다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            evaluation_state=EvaluationState.AI_PROCESSING,
            evaluation_transaction_id=transaction_id,
            evaluation_edited_at=edited_at,
        )

    async def find_small_checkup_ids_by_codes(self, codes: list[str]) -> dict[str, int]:
        """소검사 코드 → 번호. 없는 코드는 빠진다."""
        rows = await SmallCheckup.filter(code__in=codes).values_list("code", "id")
        return dict(rows)

    async def find_evaluations(self, dispatch_id: int) -> list[CheckupResultEvaluation]:
        """저장된 판정 결과. 넣은 순서로, 소검사를 함께 가져온다."""
        return (
            await CheckupResultEvaluation.filter(dispatch_id=dispatch_id)
            .select_related("small_checkup")
            .order_by("id")
        )

    async def replace_evaluations(
        self, dispatch_id: int, evaluations: list[EvaluationRowData]
    ) -> None:
        """판정 결과를 통째로 바꾼다. 이번 판정에 없는 항목이 남으면 안 된다 (기존과 같음).

        트랜잭션 안에서 부른다.
        """
        await CheckupResultEvaluation.filter(dispatch_id=dispatch_id).delete()
        await CheckupResultEvaluation.bulk_create(
            [
                CheckupResultEvaluation(
                    dispatch_id=dispatch_id,
                    small_checkup_id=row.small_checkup_id,
                    level=row.level,
                    origin_value=row.origin_value,
                    ai_ref_value=row.ai_ref_value,
                    ai_ref_unit=row.ai_ref_unit,
                    fail_reason=row.fail_reason,
                )
                for row in evaluations
            ]
        )

    async def update_evaluation_state(
        self, dispatch_id: int, evaluation_state: EvaluationState
    ) -> None:
        """콜백으로 정한 유소견 상태. 시스템 처리라 evaluation_edited_at 은 바꾸지 않는다."""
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

    async def create_summary_state_log(
        self, dispatch_id: int, state: SummaryState, account_id: int | None
    ) -> None:
        """종합소견 상태 이력 한 줄. 변경자가 없으면 시스템이다."""
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id,
            account_id=account_id,
            state_type=DispatchStateType.SUMMARY,
            state=state,
        )
