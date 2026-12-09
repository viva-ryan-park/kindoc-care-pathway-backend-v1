from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.accounts.dependencies import get_account_service
from app.accounts.schemas import AccountResponse
from app.accounts.service import AccountService
from app.auth_sessions.dependencies import get_current_account
from app.auth_sessions.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/me", tags=["내 정보"])


@router.get(
    "",
    response_model=ApiResponse[AccountResponse],
    status_code=status.HTTP_200_OK,
    summary="내 계정 정보",
)
async def get_my_account(
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[AccountService, Depends(get_account_service)],
) -> ApiResponse[AccountResponse]:
    """로그인하지 않았거나 세션이 끝났으면 401 UNAUTHENTICATED."""
    return ok(await service.get_account(current_account.account_id))
