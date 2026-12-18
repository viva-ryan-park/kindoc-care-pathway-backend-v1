from typing import Annotated

from fastapi import Depends

from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_items.dependencies import get_checkup_item_service
from app.checkup_items.service import CheckupItemService
from app.small_checkups.repository import SmallCheckupRepository
from app.small_checkups.service import SmallCheckupService


def get_small_checkup_repository() -> SmallCheckupRepository:
    return SmallCheckupRepository()


def get_small_checkup_service(
    repository: Annotated[SmallCheckupRepository, Depends(get_small_checkup_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
    checkup_item_service: Annotated[CheckupItemService, Depends(get_checkup_item_service)],
) -> SmallCheckupService:
    return SmallCheckupService(repository, audit_service, checkup_item_service)
