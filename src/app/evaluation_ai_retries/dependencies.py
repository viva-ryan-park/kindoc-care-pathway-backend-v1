from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.evaluation_ai_retries.repository import EvaluationAiRetryRepository
from app.evaluation_ai_retries.service import EvaluationAiRetrySendService, EvaluationAiRetryService
from app.evaluation_classifications.dependencies import (
    get_evaluation_classification_repository,
    get_evaluation_classification_service,
)
from app.evaluation_followups.dependencies import (
    get_evaluation_followup_repository,
    get_evaluation_followup_service,
)
from app.evaluation_states.dependencies import (
    get_evaluation_state_repository,
    get_evaluation_state_service,
)
from app.evaluations.dependencies import (
    get_evaluation_repository,
    get_evaluation_reservation_service,
)
from app.integrations.innerpink.dependencies import get_innerpink_client


def get_evaluation_ai_retry_repository() -> EvaluationAiRetryRepository:
    return EvaluationAiRetryRepository()


def get_evaluation_ai_retry_service(
    repository: Annotated[EvaluationAiRetryRepository, Depends(get_evaluation_ai_retry_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> EvaluationAiRetryService:
    return EvaluationAiRetryService(repository, is_enabled=settings.evaluation_ai_retry_enabled)


def build_evaluation_ai_retry_send_service(settings: Settings) -> EvaluationAiRetrySendService:
    """다시 보내는 작업이 쓰는 service. 요청 밖이라 Depends 를 쓰지 않는다.

    아직 작업(app/worker.py)에 등록하지 않았다. EVALUATION_AI_RETRY_ENABLED 를 켜기 전에 등록한다.
    """
    repository = get_evaluation_ai_retry_repository()
    state_service = get_evaluation_state_service(get_evaluation_state_repository())
    return EvaluationAiRetrySendService(
        repository,
        get_evaluation_ai_retry_service(repository, settings),
        get_evaluation_classification_service(
            get_evaluation_classification_repository(),
            state_service,
            get_evaluation_reservation_service(get_evaluation_repository(), state_service),
            get_evaluation_followup_service(get_evaluation_followup_repository()),
        ),
        get_innerpink_client(settings),
    )
