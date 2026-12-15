from typing import Annotated

from fastapi import Depends

from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.service import CheckupCenterService


def get_checkup_center_repository() -> CheckupCenterRepository:
    return CheckupCenterRepository()


def get_checkup_center_service(
    repository: Annotated[CheckupCenterRepository, Depends(get_checkup_center_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
) -> CheckupCenterService:
    return CheckupCenterService(repository, audit_service)
