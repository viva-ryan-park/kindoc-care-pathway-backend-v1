from datetime import UTC, datetime

from app.checkup_result_summaries.schemas import SummaryCancelData, SummaryConfirmData
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
)
from app.enums.checkup_results import DispatchStateType, SendState, SummaryKind, SummaryState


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

    async def find_state_before_confirm(self, dispatch_id: int) -> SummaryState | None:
        """종합소견 확정 바로 앞의 종합소견 상태. 상태 이력에서 확정이 아닌 가장 최근 줄이다.

        여러 번 확정했어도 그 앞 상태를 준다. 이력이 없으면 None.
        """
        state = (
            await CheckupResultDispatchStateLog.filter(
                dispatch_id=dispatch_id, state_type=DispatchStateType.SUMMARY
            )
            .exclude(state=SummaryState.SUMMARY_CONFIRM)
            .order_by("-id")
            .first()
            .values_list("state", flat=True)
        )
        return SummaryState(str(state)) if state is not None else None

    async def cancel_summary_confirm(self, data: SummaryCancelData) -> None:
        """종합소견 상태를 되돌리고, 발송 상태가 있었으면 비운다. 트랜잭션 안에서 부른다.

        종합소견 줄은 건드리지 않는다 (2026-12-18 결정).
        """
        now = datetime.now(UTC)
        if data.clears_send:
            await CheckupResultDispatch.filter(id=data.dispatch_id).update(
                send_state=None, send_date=None, send_edited_at=now
            )
            await CheckupResultDispatchStateLog.create(
                dispatch_id=data.dispatch_id,
                account_id=data.account_id,
                state_type=DispatchStateType.SEND,
                state=SendState.CANCEL,
            )
        await CheckupResultDispatch.filter(id=data.dispatch_id).update(
            summary_state=data.summary_state, summary_edited_at=now
        )
        await CheckupResultDispatchStateLog.create(
            dispatch_id=data.dispatch_id,
            account_id=data.account_id,
            state_type=DispatchStateType.SUMMARY,
            state=data.summary_state,
        )
