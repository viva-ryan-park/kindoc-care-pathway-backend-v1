from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluation_lists.dependencies import get_evaluation_list_service
from app.evaluation_lists.schemas import EvaluationListQuery, EvaluationListResponse
from app.evaluation_lists.service import EvaluationListService

router = APIRouter(prefix="/evaluations", tags=["유소견 현황"])


@router.get(
    "",
    response_model=ApiResponse[EvaluationListResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 현황 목록",
)
async def list_evaluations(
    query: Annotated[EvaluationListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[EvaluationListService, Depends(get_evaluation_list_service)],
) -> ApiResponse[EvaluationListResponse]:
    """탭에서 할 일이 남은 수검자부터, 같으면 등록(수정)일시·검진일 최근 순.

    검사별 상태를 수검자마다 모아 상태를 정한다. 판정할 검사가 없는 수검자는 넣지 않는다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다. 병원코드를 고르면 그 안에서 겹치는 센터만 본다.
    기간을 주지 않으면 최근 90일(KST)이다.
    검색어(이름·생년월일)를 넣은 조회만 열람 기록(SEARCH)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 탭에 없는 칩, 모르는 값
    - 400 EVALUATION_CATEGORY_NOT_FOUND: 없는 유소견 카테고리
    """
    return ok(await service.list_evaluations(query, current_account, client))
