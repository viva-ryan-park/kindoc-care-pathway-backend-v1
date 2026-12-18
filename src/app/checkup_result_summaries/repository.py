from datetime import UTC, datetime

from app.checkup_result_summaries.schemas import SummaryConfirmData
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
)
from app.enums.checkup_results import DispatchStateType, SummaryKind, SummaryState


class CheckupResultSummaryRepository:
    async def find_dispatch_for_update(
        self, checkup_result_id: int
    ) -> CheckupResultDispatch | None:
        """종합소견 상태를 바꾸기 전에 진행 상태와 검진 결과를 잠그고 읽는다 (트랜잭션 안)."""
        return (
            await CheckupResultDispatch.select_for_update()
            .select_related("checkup_result")
            .get_or_none(checkup_result_id=checkup_result_id)
        )

    async def confirm_summary(self, data: SummaryConfirmData) -> None:
        """종합소견 확정 줄을 쌓고 진행 상태와 상태 이력을 바꾼다. 트랜잭션 안에서 부른다."""
        await CheckupResultSummary.create(
            dispatch_id=data.dispatch_id,
            summary=data.summary,
            status=SummaryKind.HUMAN_CONFIRMED,
            account_id=data.account_id,
        )
        await CheckupResultDispatch.filter(id=data.dispatch_id).update(
            summary_state=SummaryState.SUMMARY_CONFIRM,
            account_id=data.account_id,
            summary_edited_at=datetime.now(UTC),
        )
        await CheckupResultDispatchStateLog.create(
            dispatch_id=data.dispatch_id,
            account_id=data.account_id,
            state_type=DispatchStateType.SUMMARY,
            state=SummaryState.SUMMARY_CONFIRM,
        )
