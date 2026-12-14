from typing import Annotated

from fastapi import Depends

from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.service import CheckupCenterService


def get_checkup_center_repository() -> CheckupCenterRepository:
    return CheckupCenterRepository()


def get_checkup_center_service(
    repository: Annotated[CheckupCenterRepository, Depends(get_checkup_center_repository)],
) -> CheckupCenterService:
    return CheckupCenterService(repository)
