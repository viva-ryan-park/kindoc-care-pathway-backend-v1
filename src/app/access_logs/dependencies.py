from typing import Annotated

from fastapi import Depends

from app.access_logs.repository import AccessLogRepository
from app.access_logs.service import AccessLogService


def get_access_log_repository() -> AccessLogRepository:
    return AccessLogRepository()


def get_access_log_service(
    repository: Annotated[AccessLogRepository, Depends(get_access_log_repository)],
) -> AccessLogService:
    return AccessLogService(repository)
