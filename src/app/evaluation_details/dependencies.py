from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings, get_settings
from app.evaluation_details.repository import EvaluationDetailRepository
from app.evaluation_details.service import EvaluationDetailService
from app.evaluation_followups.dependencies import get_evaluation_followup_service
from app.evaluation_followups.service import EvaluationFollowupService
from app.evaluation_states.dependencies import get_evaluation_state_service
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.dependencies import (
    get_evaluation_review_service,
    get_evaluation_schedule_service,
    get_evaluation_setting_service,
)
from app.evaluations.service import (
    EvaluationReviewService,
    EvaluationScheduleService,
    EvaluationSettingService,
)


def get_evaluation_detail_repository() -> EvaluationDetailRepository:
    return EvaluationDetailRepository()


def get_evaluation_detail_service(
    repository: Annotated[EvaluationDetailRepository, Depends(get_evaluation_detail_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
    evaluation_state_service: Annotated[
        EvaluationStateService, Depends(get_evaluation_state_service)
    ],
    followup_service: Annotated[
        EvaluationFollowupService, Depends(get_evaluation_followup_service)
    ],
    review_service: Annotated[EvaluationReviewService, Depends(get_evaluation_review_service)],
    schedule_service: Annotated[
        EvaluationScheduleService, Depends(get_evaluation_schedule_service)
    ],
    setting_service: Annotated[EvaluationSettingService, Depends(get_evaluation_setting_service)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> EvaluationDetailService:
    return EvaluationDetailService(
        repository,
        center_service,
        access_log_service,
        evaluation_state_service,
        followup_service,
        review_service,
        schedule_service,
        setting_service,
        audit_service,
        allows_same_day_send=settings.environment != "prod",
    )
