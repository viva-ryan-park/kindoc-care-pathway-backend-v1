from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluation_details.dependencies import get_evaluation_detail_service
from app.evaluation_details.schemas import EvaluationDetailResponse
from app.evaluation_details.service import EvaluationDetailService

router = APIRouter(prefix="/checkup-results", tags=["유소견 현황"])


@router.get(
    "/{checkupResultId}/evaluations",
    response_model=ApiResponse[EvaluationDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 상세",
)
async def get_evaluations(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationDetailService, Depends(get_evaluation_detail_service)],
) -> ApiResponse[EvaluationDetailResponse]:
    """수검자 정보와 검사별 판정, 검토·발송 상태, 안내, 추적 설정.

    유소견 판정 대상 검사만 넣는다. AI 가 판정하지 못한 검사(분류 보류·확인불가)도 넣는다.
    검토 전 검사의 안내와 추적 설정은 지금 확정할 때 쓰일 값이다.
    볼 때마다 열람 기록(VIEW)을 남긴다.
    병원 담당자는 접근 범위 안의 운영 센터만 보고, 다룰 수 있는 센터의 병원 담당자가 아닌
    검토자·수정자(관리자 등)는 null 로 받는다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 403 ACCESS_REASON_REQUIRED: 관리자가 열람 사유를 적지 않음
    """
    return ok(await service.get_evaluations(checkup_result_id, current_account, client))
