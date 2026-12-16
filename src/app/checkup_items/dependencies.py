from typing import Annotated

from fastapi import Depends

from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.service import CheckupItemService


def get_checkup_item_repository() -> CheckupItemRepository:
    return CheckupItemRepository()


def get_checkup_item_service(
    repository: Annotated[CheckupItemRepository, Depends(get_checkup_item_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
) -> CheckupItemService:
    return CheckupItemService(repository, audit_service)
