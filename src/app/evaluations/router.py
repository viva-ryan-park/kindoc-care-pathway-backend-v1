from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.core.responses import ApiResponse, ok
from app.evaluations.dependencies import get_evaluation_service
from app.evaluations.schemas import EvaluationListQuery, EvaluationListResponse
from app.evaluations.service import EvaluationService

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
    service: Annotated[EvaluationService, Depends(get_evaluation_service)],
) -> ApiResponse[EvaluationListResponse]:
    """유소견 상태 순(결과등록 → 분류중 → 분류 성공 → 분류실패 → 검토 확정 → 발송 중 → 모두 발송),
    등록(수정)일시 최근 순.

    판정 결과는 AI 가 판정한 항목만 넣는다. 발송 현황은 검사항목마다 가장 나중 예약 줄로 센다.
    소분류 코드를 고르면 그 가운데 하나라도 높음(HIGH) 판정인 결과만 본다.
    병원 담당자는 접근 범위 안의 운영 센터만 본다. 병원코드를 고르면 그 안에서 겹치는 센터만 본다.
    기간을 주지 않으면 최근 90일(KST)이다.
    유소견 상태별 건수는 유소견 상태 필터를 뺀 같은 조건으로 센다.
    조회할 때마다 열람 기록(SEARCH)을 남긴다.

    - 400 VALIDATION_ERROR: 시작일이 종료일보다 늦음, 모르는 값
    """
    return ok(await service.list_evaluations(query, current_account, client))
