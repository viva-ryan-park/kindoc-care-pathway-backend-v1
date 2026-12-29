from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluation_reports.dependencies import get_evaluation_report_service
from app.evaluation_reports.schemas import EvaluationReportResponse
from app.evaluation_reports.service import EvaluationReportService

router = APIRouter(prefix="/evaluation-reports", tags=["유소견 보고서"])


@router.get(
    "/{checkupResultId}",
    response_model=ApiResponse[EvaluationReportResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 보고서 조회",
)
async def get_evaluation_report(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationReportService, Depends(get_evaluation_report_service)],
) -> ApiResponse[EvaluationReportResponse]:
    """보고서에 넣는 값 한 벌. 수검자, 병원, 병원 종합소견, 유소견 카드,
    검진 결과, 신체 부위별 검사 수다.

    유소견 상태가 소견확정·발송관리중·발송완료일 때만 준다. 지금 저장된 값으로 만든다.
    유소견 카드에는 정상 판정도 넣고, AI 가 판정하지 못한 항목은 넣지 않는다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다. 볼 때마다 열람 기록(VIEW)을 남긴다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 403 ACCESS_REASON_REQUIRED: 관리자가 열람 사유를 등록하지 않음
    - 409 EVALUATION_REPORT_NOT_AVAILABLE: 소견확정 전 (details 에 evaluationState)
    """
    return ok(await service.get_evaluation_report(checkup_result_id, current_account, client))
