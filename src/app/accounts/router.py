from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.accounts.dependencies import get_account_service
from app.accounts.schemas import (
    AccountDetailResponse,
    AccountListItem,
    AccountListQuery,
    AccountResponse,
)
from app.accounts.service import AccountService
from app.auth.dependencies import get_current_account_before_password_change, get_current_admin
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, PageResponse, ok

router = APIRouter(prefix="/accounts", tags=["계정"])


@router.get(
    "/me",
    response_model=ApiResponse[AccountResponse],
    status_code=status.HTTP_200_OK,
    summary="내 정보",
)
async def get_my_account(
    # 비밀번호를 바꿔야 하는 계정도 화면이 이름·변경 필요 여부를 보여 줄 수 있게 막지 않는다.
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountResponse]:
    """로그인한 계정의 정보. 액세스 토큰이 맞지 않으면 401 UNAUTHENTICATED.

    비밀번호를 바꿔야 하는 계정도 받을 수 있다 (is_password_change_required 가 참).
    """
    return ok(await service.get_account(current_account.id))


@router.get(
    "",
    response_model=ApiResponse[PageResponse[AccountListItem]],
    status_code=status.HTTP_200_OK,
    summary="계정 목록",
    # 관리자는 누구나 본다. 병원 담당자는 403 ADMIN_REQUIRED.
    dependencies=[Depends(get_current_admin)],
)
async def list_accounts(
    query: Annotated[AccountListQuery, Query()],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[PageResponse[AccountListItem]]:
    """만든 순서. 사용 여부와 관계없이 모든 계정을 본다."""
    return ok(await service.list_accounts(query))


@router.get(
    "/{accountId}",
    response_model=ApiResponse[AccountDetailResponse],
    status_code=status.HTTP_200_OK,
    summary="계정 상세",
    # 관리자는 누구나 본다. 병원 담당자는 403 ADMIN_REQUIRED.
    dependencies=[Depends(get_current_admin)],
)
async def get_account(
    # 경로의 이름도 밖에 보이므로 camelCase 로 둔다 (문서, 검증 오류 위치).
    account_id: Annotated[int, Path(alias="accountId", description="계정 번호")],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountDetailResponse]:
    """- 404 ACCOUNT_NOT_FOUND: 없는 계정"""
    return ok(await service.get_account_detail(account_id))
