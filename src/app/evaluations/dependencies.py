from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings, get_settings
from app.evaluations.repository import EvaluationRepository
from app.evaluations.service import EvaluationService


def get_evaluation_repository() -> EvaluationRepository:
    return EvaluationRepository()


def get_evaluation_service(
    repository: Annotated[EvaluationRepository, Depends(get_evaluation_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> EvaluationService:
    return EvaluationService(
        repository,
        center_service,
        access_log_service,
        allows_same_day_send=settings.environment != "prod",
    )
