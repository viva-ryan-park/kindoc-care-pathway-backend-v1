from tortoise.transactions import in_transaction

from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_summaries.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    SummaryConfirmSentError,
)
from app.checkup_result_summaries.repository import CheckupResultSummaryRepository
from app.checkup_result_summaries.schemas import (
    SummaryConfirmData,
    SummaryConfirmRequest,
    SummaryStateResponse,
)
from app.db.models import CheckupResultDispatch
from app.enums.checkup_results import SummaryState


class CheckupResultSummaryService:
    def __init__(
        self,
        repository: CheckupResultSummaryRepository,
        center_service: CheckupCenterService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service

    async def confirm_summary(
        self, checkup_result_id: int, request: SummaryConfirmRequest, account: CurrentAccount
    ) -> SummaryStateResponse:
        """종합소견을 확정한다. 지금 종합소견 상태는 보지 않는다 (기존과 같음).

        확정 줄의 작성자와 진행 상태의 작성자는 확정한 계정이다 (기존과 같음).

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 발송 상태가 있음: SummaryConfirmSentError (409)
        """
        async with in_transaction():
            dispatch = await self._find_dispatch(checkup_result_id, account)
            if dispatch.send_state is not None:
                raise SummaryConfirmSentError(details=[{"checkupResultId": checkup_result_id}])
            await self.repository.confirm_summary(
                SummaryConfirmData(
                    dispatch_id=dispatch.id, summary=request.summary, account_id=account.id
                )
            )
        return SummaryStateResponse(
            id=checkup_result_id, summary_state=SummaryState.SUMMARY_CONFIRM
        )

    async def _find_dispatch(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> CheckupResultDispatch:
        """잠근 진행 상태. 관리자는 모두, 병원 담당자는 다룰 수 있는 센터의 결과만."""
        dispatch = await self.repository.find_dispatch_for_update(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch
