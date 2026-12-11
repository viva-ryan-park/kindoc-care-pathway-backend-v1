from typing import Annotated

from fastapi import Depends

from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.service import AuditLogService


def get_audit_log_repository() -> AuditLogRepository:
    return AuditLogRepository()


def get_audit_log_service(
    repository: Annotated[AuditLogRepository, Depends(get_audit_log_repository)],
) -> AuditLogService:
    return AuditLogService(repository)
