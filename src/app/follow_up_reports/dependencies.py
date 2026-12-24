from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.service import FollowUpReportService
from app.health_ages.dependencies import get_health_age_service
from app.health_ages.service import HealthAgeService
from app.integrations.innerpink.dependencies import get_preview_token_issuer
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer


def get_follow_up_report_repository() -> FollowUpReportRepository:
    return FollowUpReportRepository()


def get_follow_up_report_service(
    repository: Annotated[FollowUpReportRepository, Depends(get_follow_up_report_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
    preview_token_issuer: Annotated[PreviewTokenIssuer, Depends(get_preview_token_issuer)],
    health_age_service: Annotated[HealthAgeService, Depends(get_health_age_service)],
) -> FollowUpReportService:
    return FollowUpReportService(
        repository, center_service, access_log_service, preview_token_issuer, health_age_service
    )
