from typing import Annotated

from fastapi import Depends

from app.ai_summaries.repository import AiSummaryRepository
from app.ai_summaries.service import AiSummaryService
from app.core.config import Settings, get_settings
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.dependencies import get_innerpink_client


def get_ai_summary_repository() -> AiSummaryRepository:
    return AiSummaryRepository()


def get_ai_summary_service(
    repository: Annotated[AiSummaryRepository, Depends(get_ai_summary_repository)],
    innerpink_client: Annotated[InnerpinkClient, Depends(get_innerpink_client)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AiSummaryService:
    return AiSummaryService(
        repository, innerpink_client, settings.ai_user_key_secret.get_secret_value()
    )
