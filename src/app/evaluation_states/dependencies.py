from typing import Annotated

from fastapi import Depends

from app.evaluation_states.repository import EvaluationStateRepository
from app.evaluation_states.service import EvaluationStateService


def get_evaluation_state_repository() -> EvaluationStateRepository:
    return EvaluationStateRepository()


def get_evaluation_state_service(
    repository: Annotated[EvaluationStateRepository, Depends(get_evaluation_state_repository)],
) -> EvaluationStateService:
    return EvaluationStateService(repository)
