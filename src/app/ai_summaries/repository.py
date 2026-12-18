from datetime import datetime

from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
)
from app.enums.checkup_results import DispatchStateType, SummaryState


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
