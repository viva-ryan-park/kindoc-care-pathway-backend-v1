from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings, get_settings
from app.evaluation_states.dependencies import get_evaluation_state_service
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.repository import EvaluationRepository
from app.evaluations.service import (
    EvaluationReservationService,
    EvaluationSendService,
    EvaluationService,
)
from app.integrations.msghub.dependencies import get_msghub_client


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


def get_evaluation_reservation_service(
    repository: Annotated[EvaluationRepository, Depends(get_evaluation_repository)],
    evaluation_state_service: Annotated[
        EvaluationStateService, Depends(get_evaluation_state_service)
    ],
) -> EvaluationReservationService:
    return EvaluationReservationService(repository, evaluation_state_service)


def build_evaluation_send_service(settings: Settings) -> EvaluationSendService:
    """발송 작업(app/worker.py)이 쓰는 service. 요청 밖이라 Depends 를 쓰지 않는다."""
    return EvaluationSendService(
        get_evaluation_repository(),
        get_msghub_client(settings),
        environment=settings.environment,
        adoc_web_url=settings.adoc_web_url,
        send_time=settings.evaluation_alimtalk_send_time,
    )
