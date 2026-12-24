from typing import Annotated

from fastapi import Depends

from app.ai_summaries.dependencies import get_ai_summary_service
from app.ai_summaries.service import AiSummaryService
from app.checkup_result_uploads.repository import CheckupResultUploadRepository
from app.checkup_result_uploads.service import CheckupResultUploadService
from app.checkup_results.dependencies import get_checkup_result_service
from app.checkup_results.service import CheckupResultService
from app.health_ages.dependencies import get_health_age_service
from app.health_ages.service import HealthAgeService


def get_checkup_result_upload_repository() -> CheckupResultUploadRepository:
    return CheckupResultUploadRepository()


def get_checkup_result_upload_service(
    repository: Annotated[
        CheckupResultUploadRepository, Depends(get_checkup_result_upload_repository)
    ],
    checkup_result_service: Annotated[CheckupResultService, Depends(get_checkup_result_service)],
    ai_summary_service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
    health_age_service: Annotated[HealthAgeService, Depends(get_health_age_service)],
) -> CheckupResultUploadService:
    return CheckupResultUploadService(
        repository, checkup_result_service, ai_summary_service, health_age_service
    )
