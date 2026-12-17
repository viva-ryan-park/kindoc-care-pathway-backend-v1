from typing import Annotated

from fastapi import Depends

from app.checkup_result_uploads.repository import CheckupResultUploadRepository
from app.checkup_result_uploads.service import CheckupResultUploadService


def get_checkup_result_upload_repository() -> CheckupResultUploadRepository:
    return CheckupResultUploadRepository()


def get_checkup_result_upload_service(
    repository: Annotated[
        CheckupResultUploadRepository, Depends(get_checkup_result_upload_repository)
    ],
) -> CheckupResultUploadService:
    return CheckupResultUploadService(repository)
