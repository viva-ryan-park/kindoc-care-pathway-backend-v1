from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.auth.dependencies import get_current_account
from app.core.responses import ApiResponse, ok
from app.evaluation_categories.dependencies import get_evaluation_category_service
from app.evaluation_categories.schemas import EvaluationCategoryResponse
from app.evaluation_categories.service import EvaluationCategoryService

router = APIRouter(
    prefix="/evaluation-categories",
    tags=["유소견 현황"],
    dependencies=[Depends(get_current_account)],
)


@router.get(
    "",
    response_model=ApiResponse[list[EvaluationCategoryResponse]],
    status_code=status.HTTP_200_OK,
    summary="유소견 카테고리 목록",
)
async def list_evaluation_categories(
    service: Annotated[EvaluationCategoryService, Depends(get_evaluation_category_service)],
) -> ApiResponse[list[EvaluationCategoryResponse]]:
    """화면에 보이는 순서의 유소견 카테고리 전부."""
    return ok(await service.list_categories())
