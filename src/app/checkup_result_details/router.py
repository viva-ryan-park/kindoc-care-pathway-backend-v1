from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_result_details.dependencies import get_checkup_result_detail_service
from app.checkup_result_details.schemas import CheckupResultDetailResponse
from app.checkup_result_details.service import CheckupResultDetailService
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@router.get(
    "/{checkupResultId}",
    response_model=ApiResponse[CheckupResultDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="검진 결과 상세",
)
async def get_checkup_result(
    checkup_result_id: Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupResultDetailService, Depends(get_checkup_result_detail_service)],
) -> ApiResponse[CheckupResultDetailResponse]:
    """수검자, 검진 정보, 중분류별 결과 값, 가장 최근 소견. 볼 때마다 열람 기록(VIEW)을 남긴다.

    병원 담당자는 접근 범위 안의 운영 센터만 본다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.get_checkup_result(checkup_result_id, current_account, client))
