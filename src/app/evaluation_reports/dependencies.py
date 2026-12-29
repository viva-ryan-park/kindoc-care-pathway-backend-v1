from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.evaluation_followups.dependencies import get_evaluation_followup_service
from app.evaluation_followups.service import EvaluationFollowupService
from app.evaluation_reports.repository import EvaluationReportRepository
from app.evaluation_reports.service import EvaluationReportService
from app.evaluation_states.dependencies import get_evaluation_state_service
from app.evaluation_states.service import EvaluationStateService


def get_evaluation_report_repository() -> EvaluationReportRepository:
    return EvaluationReportRepository()


def get_evaluation_report_service(
    repository: Annotated[EvaluationReportRepository, Depends(get_evaluation_report_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
    evaluation_state_service: Annotated[
        EvaluationStateService, Depends(get_evaluation_state_service)
    ],
    followup_service: Annotated[
        EvaluationFollowupService, Depends(get_evaluation_followup_service)
    ],
) -> EvaluationReportService:
    return EvaluationReportService(
        repository, center_service, access_log_service, evaluation_state_service, followup_service
    )
