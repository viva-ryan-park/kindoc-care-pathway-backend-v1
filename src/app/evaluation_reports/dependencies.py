from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.evaluation_reports.repository import EvaluationReportRepository
from app.evaluation_reports.service import EvaluationReportService


def get_evaluation_report_repository() -> EvaluationReportRepository:
    return EvaluationReportRepository()


def get_evaluation_report_service(
    repository: Annotated[EvaluationReportRepository, Depends(get_evaluation_report_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
) -> EvaluationReportService:
    return EvaluationReportService(repository, center_service, access_log_service)
