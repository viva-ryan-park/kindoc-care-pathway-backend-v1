from typing import Annotated

from fastapi import Depends

from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_memos.repository import CheckupResultMemoRepository
from app.checkup_result_memos.service import CheckupResultMemoService


def get_checkup_result_memo_repository() -> CheckupResultMemoRepository:
    return CheckupResultMemoRepository()


def get_checkup_result_memo_service(
    repository: Annotated[CheckupResultMemoRepository, Depends(get_checkup_result_memo_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
) -> CheckupResultMemoService:
    return CheckupResultMemoService(repository, center_service, audit_service)
