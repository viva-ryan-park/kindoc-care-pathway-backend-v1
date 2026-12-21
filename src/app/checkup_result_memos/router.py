from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_result_memos.dependencies import get_checkup_result_memo_service
from app.checkup_result_memos.schemas import MemoCreateRequest, MemoListQuery, MemoListResponse
from app.checkup_result_memos.service import CheckupResultMemoService
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/checkup-results", tags=["검진 결과 메모"])

_CheckupResultId = Annotated[int, Path(alias="checkupResultId", description="검진 결과 번호")]


@router.get(
    "/{checkupResultId}/memos",
    response_model=ApiResponse[MemoListResponse],
    status_code=status.HTTP_200_OK,
    summary="검진 결과 메모 목록",
)
async def list_memos(
    checkup_result_id: _CheckupResultId,
    query: Annotated[MemoListQuery, Query()],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[CheckupResultMemoService, Depends(get_checkup_result_memo_service)],
) -> ApiResponse[MemoListResponse]:
    """작성 구분(writer)의 메모를 최신순으로 준다. 기본 10개씩이다.

    관리자는 ADMIN·HOSPITAL 을 골라 본다. 병원 담당자는 무엇을 보내도 HOSPITAL 메모만 본다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.list_memos(checkup_result_id, query, current_account))


@router.post(
    "/{checkupResultId}/memos",
    response_model=ApiResponse[MemoListResponse],
    status_code=status.HTTP_200_OK,
    summary="검진 결과 메모 쓰기",
)
async def create_memo(
    checkup_result_id: _CheckupResultId,
    request: MemoCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupResultMemoService, Depends(get_checkup_result_memo_service)],
) -> ApiResponse[MemoListResponse]:
    """메모를 쓴다. 작성 구분은 계정 역할로 정하고(관리자 ADMIN, 병원 담당자 HOSPITAL),
    그 구분의 첫 페이지를 준다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    """
    return ok(await service.create_memo(checkup_result_id, request, current_account, client))


@router.delete(
    "/{checkupResultId}/memos/{memoId}",
    response_model=ApiResponse[MemoListResponse],
    status_code=status.HTTP_200_OK,
    summary="검진 결과 메모 지우기",
)
async def delete_memo(
    checkup_result_id: _CheckupResultId,
    memo_id: Annotated[int, Path(alias="memoId", description="메모 번호")],
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupResultMemoService, Depends(get_checkup_result_memo_service)],
) -> ApiResponse[MemoListResponse]:
    """자기가 쓴 메모를 지우고, 자기 작성 구분의 첫 페이지를 준다.

    - 404 CHECKUP_RESULT_NOT_FOUND: 없는 검진 결과
    - 404 MEMO_NOT_FOUND: 이 결과에 없는 메모
    - 403 CENTER_ACCESS_DENIED: 다룰 수 없는 센터의 결과
    - 403 MEMO_DELETE_DENIED: 남이 쓴 메모
    """
    return ok(await service.delete_memo(checkup_result_id, memo_id, current_account, client))
