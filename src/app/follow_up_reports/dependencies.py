from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.service import FollowUpReportService, FollowUpSendService
from app.health_ages.dependencies import get_health_age_service
from app.health_ages.service import HealthAgeService
from app.integrations.msghub.dependencies import get_msghub_client


def get_follow_up_report_repository() -> FollowUpReportRepository:
    return FollowUpReportRepository()


def get_follow_up_report_service(
    repository: Annotated[FollowUpReportRepository, Depends(get_follow_up_report_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
    health_age_service: Annotated[HealthAgeService, Depends(get_health_age_service)],
) -> FollowUpReportService:
    return FollowUpReportService(repository, center_service, access_log_service, health_age_service)


def build_follow_up_send_service(settings: Settings) -> FollowUpSendService:
    """발송 작업(app/worker.py)이 쓰는 service. 요청 밖이라 Depends 를 쓰지 않는다."""
    return FollowUpSendService(
        get_follow_up_report_repository(),
        get_msghub_client(settings),
        environment=settings.environment,
        # 두 알림톡이 같은 시각을 쓴다
        send_time=settings.evaluation_alimtalk_send_time,
    )
