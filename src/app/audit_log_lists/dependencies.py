from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.audit_log_lists.repository import AuditLogListRepository
from app.audit_log_lists.service import AuditLogListService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService


def get_audit_log_list_repository() -> AuditLogListRepository:
    return AuditLogListRepository()


def get_audit_log_list_service(
    repository: Annotated[AuditLogListRepository, Depends(get_audit_log_list_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
) -> AuditLogListService:
    return AuditLogListService(repository, center_service, access_log_service)
