from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import get_current_account
from app.checkup_result_inputs.dependencies import get_result_input_checkup_service
from app.checkup_result_inputs.schemas import ResultInputCheckupGroup, ResultInputCheckupQuery
from app.checkup_result_inputs.service import ResultInputCheckupService
from app.core.responses import ApiResponse, ok

# 로그인한 계정이면 누구나 쓴다. 관리용 /small-checkups 는 관리자 전용 그대로다.
router = APIRouter(
    prefix="/small-checkups", tags=["검사항목"], dependencies=[Depends(get_current_account)]
)


@router.get(
    "/result-input",
    response_model=ApiResponse[list[ResultInputCheckupGroup]],
    status_code=status.HTTP_200_OK,
    summary="결과 입력용 검사항목 목록",
)
async def list_result_input_checkups(
    query: Annotated[ResultInputCheckupQuery, Query()],
    service: Annotated[ResultInputCheckupService, Depends(get_result_input_checkup_service)],
) -> ApiResponse[list[ResultInputCheckupGroup]]:
    """검진 결과 등록·수정 화면의 검사항목 추가에 쓴다. 페이지 없이 모두 준다.

    결과 입력 대상이면서 사용 중인 소분류만 중분류로 묶어 중분류 번호 순서로 준다.
    검색어가 중분류나 그 안 소분류 하나와 맞으면 그 중분류의 소분류를 모두 준다.
    """
    return ok(await service.list_result_input_checkups(query))
