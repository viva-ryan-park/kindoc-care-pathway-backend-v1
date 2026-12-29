from typing import Annotated

from fastapi import Depends

from app.evaluation_categories.repository import EvaluationCategoryRepository
from app.evaluation_categories.service import EvaluationCategoryService


def get_evaluation_category_repository() -> EvaluationCategoryRepository:
    return EvaluationCategoryRepository()


def get_evaluation_category_service(
    repository: Annotated[
        EvaluationCategoryRepository, Depends(get_evaluation_category_repository)
    ],
) -> EvaluationCategoryService:
    return EvaluationCategoryService(repository)
