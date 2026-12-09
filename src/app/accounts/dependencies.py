from typing import Annotated

from fastapi import Depends

from app.accounts.repository import AccountRepository
from app.accounts.service import AccountService


def get_account_repository() -> AccountRepository:
    return AccountRepository()


def get_account_service(
    repository: Annotated[AccountRepository, Depends(get_account_repository)],
) -> AccountService:
    return AccountService(repository)
