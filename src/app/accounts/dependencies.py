from typing import Annotated

from fastapi import Depends

from app.accounts.repository import AccountRepository
from app.accounts.service import AccountService
from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService


def get_account_repository() -> AccountRepository:
    return AccountRepository()


def get_account_service(
    repository: Annotated[AccountRepository, Depends(get_account_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> AccountService:
    return AccountService(repository, audit_service, center_service)
