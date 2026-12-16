from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.auth.dependencies import get_current_admin
from app.checkup_items.dependencies import get_checkup_item_service
from app.checkup_items.schemas import LargeCheckupTreeItem
from app.checkup_items.service import CheckupItemService
from app.core.responses import ApiResponse, ok

# 검사항목 관리는 관리자 누구나 쓴다. 병원 담당자는 403 ADMIN_REQUIRED.
large_checkup_router = APIRouter(
    prefix="/large-checkups", tags=["검사항목"], dependencies=[Depends(get_current_admin)]
)


@large_checkup_router.get(
    "",
    response_model=ApiResponse[list[LargeCheckupTreeItem]],
    status_code=status.HTTP_200_OK,
    summary="분류 나무",
)
async def list_large_checkups(
    service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> ApiResponse[list[LargeCheckupTreeItem]]:
    """모든 대분류와 그 아래 중분류. 둘 다 코드 뒤 숫자 순서 (CA2 가 CA10 보다 앞)."""
    return ok(await service.list_large_checkups())
