from typing import Annotated

from fastapi import Depends

from app.checkup_result_inputs.repository import ResultInputCheckupRepository
from app.checkup_result_inputs.service import ResultInputCheckupService


def get_result_input_checkup_repository() -> ResultInputCheckupRepository:
    return ResultInputCheckupRepository()


def get_result_input_checkup_service(
    repository: Annotated[
        ResultInputCheckupRepository, Depends(get_result_input_checkup_repository)
    ],
) -> ResultInputCheckupService:
    return ResultInputCheckupService(repository)
