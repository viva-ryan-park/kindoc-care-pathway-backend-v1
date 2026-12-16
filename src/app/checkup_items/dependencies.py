from typing import Annotated

from fastapi import Depends

from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.service import CheckupItemService


def get_checkup_item_repository() -> CheckupItemRepository:
    return CheckupItemRepository()


def get_checkup_item_service(
    repository: Annotated[CheckupItemRepository, Depends(get_checkup_item_repository)],
) -> CheckupItemService:
    return CheckupItemService(repository)
