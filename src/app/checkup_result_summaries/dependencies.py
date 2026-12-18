from typing import Annotated

from fastapi import Depends

from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_summaries.repository import CheckupResultSummaryRepository
from app.checkup_result_summaries.service import CheckupResultSummaryService


def get_checkup_result_summary_repository() -> CheckupResultSummaryRepository:
    return CheckupResultSummaryRepository()


def get_checkup_result_summary_service(
    repository: Annotated[
        CheckupResultSummaryRepository, Depends(get_checkup_result_summary_repository)
    ],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> CheckupResultSummaryService:
    return CheckupResultSummaryService(repository, center_service)
