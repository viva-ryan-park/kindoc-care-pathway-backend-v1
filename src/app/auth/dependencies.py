from typing import Annotated

from fastapi import Depends

from app.accounts.dependencies import get_account_service
from app.accounts.service import AccountService
from app.auth.service import AuthService
from app.core.config import Settings, get_settings


def get_auth_service(
    account_service: Annotated[AccountService, Depends(get_account_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    return AuthService(account_service, settings)
