from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_results.dependencies import get_checkup_result_service
from app.checkup_results.schemas import CheckupResultCreateRequest, CheckupResultCreateResponse
from app.checkup_results.service import CheckupResultService
from app.core.responses import ApiResponse, ok

# 관리자는 모든 센터, 병원 담당자는 소속 센터의 범위 안에서 쓴다.
router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@router.post(
    "",
    response_model=ApiResponse[CheckupResultCreateResponse],
    status_code=status.HTTP_201_CREATED,
    summary="검진 결과 개별 등록",
)
async def create_checkup_result(
    request: CheckupResultCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupResultService, Depends(get_checkup_result_service)],
) -> ApiResponse[CheckupResultCreateResponse]:
    """현장 검진 결과를 하나 등록한다. 검진일은 날짜로 받아 그날 0시(KST)로 저장한다.

    CH673(종합소견)은 결과 값이 아니라 병원 원래 소견으로 저장한다.

    - 403 CENTER_ACCESS_DENIED: 병원 담당자가 범위 밖 센터로 등록
    - 404 CENTER_CODE_NOT_FOUND: 없는 병원코드
    - 409 CHECKUP_RESULT_DUPLICATED: 수검자·센터·검진일이 같은 결과가 있음 (details 에 번호)
    - 422 THIRD_PARTY_CONSENT_REQUIRED: 정보제공동의 거짓
    - 422 CHECKUP_RESULT_VALUE_EMPTY: 빈 결과 값
    - 422 CENTER_NOT_OPERATING: 운영하지 않는 센터
    - 422 CHECKUP_CODE_UNKNOWN: 없는 검사 코드
    - 422 CHECKUP_RESULT_NOT_ALLOWED: 결과 입력 대상이 아닌 항목
    - 422 CHECKUP_RESULT_VALUE_INVALID: 값 형식이 틀림
    - 400 VALIDATION_ERROR: 형식이 틀림, 결과 값이 하나도 없음
    """
    return ok(await service.create_checkup_result(request, current_account, client))
