from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.account_management.dependencies import get_account_management_service
from app.account_management.schemas import AccountListQuery, ManagedAccountResponse
from app.account_management.service import AccountManagementService
from app.auth_sessions.dependencies import get_current_admin
from app.auth_sessions.schemas import CurrentAccount
from app.core.pagination import PageParams
from app.core.responses import ApiResponse, PageResponse, ok

router = APIRouter(prefix="/accounts", tags=["계정 관리"])


@router.get(
    "",
    response_model=ApiResponse[PageResponse[ManagedAccountResponse]],
    status_code=status.HTTP_200_OK,
    summary="계정 목록",
)
async def list_accounts(
    _: Annotated[CurrentAccount, Depends(get_current_admin)],
    query: Annotated[AccountListQuery, Query()],
    params: Annotated[PageParams, Depends()],
    service: Annotated[AccountManagementService, Depends(get_account_management_service)],
) -> ApiResponse[PageResponse[ManagedAccountResponse]]:
    """최근에 만든 계정 순. 이름·아이디 단어, 소속 센터, 상태로 거를 수 있다.

    관리자만 (403 FORBIDDEN).
    """
    return ok(await service.list_accounts(query, params))


@router.get(
    "/{account_id}",
    response_model=ApiResponse[ManagedAccountResponse],
    status_code=status.HTTP_200_OK,
    summary="계정 한 개",
)
async def get_account(
    account_id: int,
    _: Annotated[CurrentAccount, Depends(get_current_admin)],
    service: Annotated[AccountManagementService, Depends(get_account_management_service)],
) -> ApiResponse[ManagedAccountResponse]:
    """없으면 404 ACCOUNT_NOT_FOUND. 관리자만 (403 FORBIDDEN)."""
    return ok(await service.get_account(account_id))
