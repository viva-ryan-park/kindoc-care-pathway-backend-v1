from typing import Annotated

from fastapi import Depends

from app.checkup_result_values.repository import CheckupResultValueRepository
from app.checkup_result_values.service import CheckupResultValueService


def get_checkup_result_value_repository() -> CheckupResultValueRepository:
    return CheckupResultValueRepository()


def get_checkup_result_value_service(
    repository: Annotated[
        CheckupResultValueRepository, Depends(get_checkup_result_value_repository)
    ],
) -> CheckupResultValueService:
    return CheckupResultValueService(repository)
