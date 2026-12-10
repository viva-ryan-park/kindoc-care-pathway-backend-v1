from typing import Annotated

from fastapi import Depends

from app.account_management.service import AccountManagementService
from app.accounts.dependencies import get_account_service
from app.accounts.service import AccountService
from app.auth_sessions.dependencies import get_auth_session_service
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings, get_settings


def get_account_management_service(
    account_service: Annotated[AccountService, Depends(get_account_service)],
    auth_session_service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AccountManagementService:
    return AccountManagementService(account_service, auth_session_service, settings)
