from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.evaluation_categories.dependencies import get_evaluation_category_service
from app.evaluation_categories.service import EvaluationCategoryService
from app.evaluation_lists.repository import EvaluationListRepository
from app.evaluation_lists.service import EvaluationListService
from app.evaluation_states.dependencies import get_evaluation_state_service
from app.evaluation_states.service import EvaluationStateService


def get_evaluation_list_repository() -> EvaluationListRepository:
    return EvaluationListRepository()


def get_evaluation_list_service(
    repository: Annotated[EvaluationListRepository, Depends(get_evaluation_list_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
    category_service: Annotated[
        EvaluationCategoryService, Depends(get_evaluation_category_service)
    ],
    evaluation_state_service: Annotated[
        EvaluationStateService, Depends(get_evaluation_state_service)
    ],
) -> EvaluationListService:
    return EvaluationListService(
        repository,
        center_service,
        access_log_service,
        category_service,
        evaluation_state_service,
    )
