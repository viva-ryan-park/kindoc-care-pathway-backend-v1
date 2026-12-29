from typing import Annotated

from fastapi import Depends

from app.evaluation_classifications.repository import EvaluationClassificationRepository
from app.evaluation_classifications.service import EvaluationClassificationService
from app.evaluation_followups.dependencies import get_evaluation_followup_service
from app.evaluation_followups.service import EvaluationFollowupService
from app.evaluation_states.dependencies import get_evaluation_state_service
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.dependencies import get_evaluation_reservation_service
from app.evaluations.service import EvaluationReservationService


def get_evaluation_classification_repository() -> EvaluationClassificationRepository:
    return EvaluationClassificationRepository()


def get_evaluation_classification_service(
    repository: Annotated[
        EvaluationClassificationRepository, Depends(get_evaluation_classification_repository)
    ],
    evaluation_state_service: Annotated[
        EvaluationStateService, Depends(get_evaluation_state_service)
    ],
    reservation_service: Annotated[
        EvaluationReservationService, Depends(get_evaluation_reservation_service)
    ],
    followup_service: Annotated[
        EvaluationFollowupService, Depends(get_evaluation_followup_service)
    ],
) -> EvaluationClassificationService:
    return EvaluationClassificationService(
        repository, evaluation_state_service, reservation_service, followup_service
    )
