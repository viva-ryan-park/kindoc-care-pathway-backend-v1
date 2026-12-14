from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.accounts.dependencies import get_account_service
from app.accounts.schemas import AccountResponse
from app.accounts.service import AccountService
from app.auth.dependencies import get_current_account_before_password_change
from app.auth.schemas import CurrentAccount
from app.core.responses import ApiResponse, ok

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
