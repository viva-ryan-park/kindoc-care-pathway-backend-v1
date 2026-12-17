from typing import Annotated

from fastapi import Depends

from app.access_logs.dependencies import get_access_log_service
from app.access_logs.service import AccessLogService
from app.checkup_centers.dependencies import get_checkup_center_service
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_lists.repository import CheckupResultListRepository
from app.checkup_result_lists.service import CheckupResultListService


def get_checkup_result_list_repository() -> CheckupResultListRepository:
    return CheckupResultListRepository()


def get_checkup_result_list_service(
    repository: Annotated[CheckupResultListRepository, Depends(get_checkup_result_list_repository)],
    center_service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
    access_log_service: Annotated[AccessLogService, Depends(get_access_log_service)],
) -> CheckupResultListService:
    return CheckupResultListService(repository, center_service, access_log_service)
