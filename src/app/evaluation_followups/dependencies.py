from typing import Annotated

from fastapi import Depends

from app.evaluation_followups.repository import EvaluationFollowupRepository
from app.evaluation_followups.service import EvaluationFollowupService


def get_evaluation_followup_repository() -> EvaluationFollowupRepository:
    return EvaluationFollowupRepository()


def get_evaluation_followup_service(
    repository: Annotated[
        EvaluationFollowupRepository, Depends(get_evaluation_followup_repository)
    ],
) -> EvaluationFollowupService:
    return EvaluationFollowupService(repository)
