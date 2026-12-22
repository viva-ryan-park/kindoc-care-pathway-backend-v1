from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_result_lists.dependencies import get_checkup_result_list_service
from app.checkup_result_lists.schemas import CheckupResultListQuery, CheckupResultListResponse
from app.checkup_result_lists.service import CheckupResultListService
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@router.get(
    "",
    response_model=ApiResponse[CheckupResultListResponse],
    status_code=status.HTTP_200_OK,
    summary="종합소견 목록",
)
async def list_checkup_results(
    query: Annotated[CheckupResultListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupResultListService, Depends(get_checkup_result_list_service)],
) -> ApiResponse[CheckupResultListResponse]:
    """상태 순(등록완료 → 소견생성중 → 소견생성 → 소견확정 → 생성실패), 등록(수정)일시 최근 순.

    병원 담당자는 접근 범위 안의 운영 센터만 본다. 병원코드를 고르면 그 안에서 겹치는 센터만 본다.
    기간을 주지 않으면 최근 90일(KST)이다. 상태별 건수는 상태 필터를 뺀 같은 조건으로 센다.
    검색어(이름·생년월일)를 넣은 조회만 열람 기록(SEARCH)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_checkup_results(query, current_account, client))
