from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.schemas import AccessReasonCreateRequest
from app.access_logs.service import AccessLogService
from app.auth.dependencies import get_current_admin
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/checkup-results", tags=["열람 사유"])


@router.post(
    "/{checkupResultId}/access-reasons",
    response_model=ApiResponse[None],
    status_code=status.HTTP_201_CREATED,
    summary="관리자의 열람 사유 등록",
)
async def register_access_reason(
    checkup_result_id: Annotated[
        int, Path(alias="checkupResultId", description="열 검진 결과 번호")
    ],
    request: AccessReasonCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    service: Annotated[AccessLogService, Depends(get_access_log_service)],
) -> ApiResponse[None]:
    """관리자가 수검자 상세(검진 결과·유소견·추적관찰)를 열기 전에 사유를 등록한다.

    등록한 사유는 그 검진 결과에 이번 로그인 동안 통한다. 다시 로그인하면 다시 등록한다.
    상세를 열 때마다 열람 기록(VIEW)에 이 사유가 함께 남는다.
    사유 없이 상세를 부르면 403 ACCESS_REASON_REQUIRED 다. 병원 담당자는 쓰지 않는다.

    - 400 VALIDATION_ERROR: 모르는 사유, 기타인데 상세 사유가 없음, 상세 사유가 255자를 넘음
    - 403 ADMIN_REQUIRED: 관리자가 아님
    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    """
    await service.register_reason(checkup_result_id, request, current_account)
    return ok(None)
