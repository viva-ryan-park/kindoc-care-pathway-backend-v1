from typing import Annotated

from fastapi import Depends

from app.ai_summaries.dependencies import get_ai_summary_service
from app.ai_summaries.service import AiSummaryService
from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_values.dependencies import get_checkup_result_value_service
from app.checkup_result_values.service import CheckupResultValueService
from app.checkup_results.repository import CheckupResultRepository
from app.checkup_results.service import CheckupResultService
from app.evaluation_states.dependencies import get_evaluation_state_service
from app.evaluation_states.service import EvaluationStateService
from app.health_ages.dependencies import get_health_age_service
from app.health_ages.service import HealthAgeService


def get_checkup_result_repository() -> CheckupResultRepository:
    return CheckupResultRepository()


def get_checkup_result_service(
    repository: Annotated[CheckupResultRepository, Depends(get_checkup_result_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    value_service: Annotated[CheckupResultValueService, Depends(get_checkup_result_value_service)],
    ai_summary_service: Annotated[AiSummaryService, Depends(get_ai_summary_service)],
    health_age_service: Annotated[HealthAgeService, Depends(get_health_age_service)],
    evaluation_state_service: Annotated[
        EvaluationStateService, Depends(get_evaluation_state_service)
    ],
) -> CheckupResultService:
    return CheckupResultService(
        repository,
        audit_service,
        center_service,
        value_service,
        ai_summary_service,
        health_age_service,
        evaluation_state_service,
    )
