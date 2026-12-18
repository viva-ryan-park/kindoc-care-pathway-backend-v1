from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.checkup_result_summaries.dependencies import get_checkup_result_summary_service
from app.checkup_result_summaries.schemas import SummaryConfirmRequest, SummaryStateResponse
from app.checkup_result_summaries.service import CheckupResultSummaryService
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@router.post(
    "/{checkupResultId}/summary",
    response_model=ApiResponse[SummaryStateResponse],
    status_code=status.HTTP_200_OK,
    summary="종합소견 확정",
)
async def confirm_summary(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    request: SummaryConfirmRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[CheckupResultSummaryService, Depends(get_checkup_result_summary_service)],
) -> ApiResponse[SummaryStateResponse]:
    """종합소견을 확정한다. 확정 소견 줄을 쌓고 종합소견 상태를 소견확정으로 바꾼다.

    지금 종합소견 상태는 보지 않는다. 확정한 계정과 시각을 남기고 상태 이력에 한 줄 쌓는다.
    응답은 번호와 종합소견 상태만 준다. 화면은 상세를 다시 불러온다.
    관리자는 모든 결과, 병원 담당자는 다룰 수 있는 센터의 결과만 확정한다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 409 CHECKUP_RESULT_LOCKED: 발송 상태가 있음 (details 에 번호)
    - 400 VALIDATION_ERROR: summary 가 없거나 빈 글
    """
    return ok(await service.confirm_summary(checkup_result_id, request, current_account))
