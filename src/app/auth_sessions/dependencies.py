from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.accounts.dependencies import get_account_service
from app.accounts.service import AccountService
from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.auth_sessions.exceptions import AdminRequiredError
from app.auth_sessions.repository import AuthSessionRepository
from app.auth_sessions.schemas import CurrentAccount
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings, get_settings
from app.enums.accounts import AccountType

# 헤더가 없을 때 FastAPI 기본 403 대신 우리 401(UNAUTHENTICATED)을 내려고 auto_error=False.
_bearer = HTTPBearer(auto_error=False, description="로그인으로 받은 액세스 토큰")


def get_auth_session_repository() -> AuthSessionRepository:
    return AuthSessionRepository()


def get_auth_session_service(
    repository: Annotated[AuthSessionRepository, Depends(get_auth_session_repository)],
    account_service: Annotated[AccountService, Depends(get_account_service)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthSessionService:
    return AuthSessionService(repository, account_service, audit_service, settings)


async def get_current_account(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> CurrentAccount:
    """로그인 사용자. 로그인이 필요한 모든 API 가 이 의존성을 쓴다 (규약 §15).

    토큰이 없거나 맞지 않으면 401 UNAUTHENTICATED.
    비밀번호를 바꿔야 하는 계정이면 403 PASSWORD_CHANGE_REQUIRED,
    2차 인증을 등록하지 않은 관리자면 403 TOTP_SETUP_REQUIRED.
    """
    return await service.authenticate(credentials.credentials if credentials else None)


async def get_current_account_before_totp_setup(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> CurrentAccount:
    """2차 인증을 등록하기 전에도 써야 하는 API(2차 인증 등록)만 쓴다.

    get_current_account 와 같고, 2차 인증을 등록하지 않은 관리자도 통과시킨다.
    비밀번호를 바꿔야 하는 계정은 막는다 (비밀번호 변경이 먼저다).
    """
    return await service.authenticate(
        credentials.credentials if credentials else None, is_totp_setup_allowed=True
    )


async def get_current_account_before_password_change(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> CurrentAccount:
    """계정을 쓸 수 있게 하는 단계 전에도 써야 하는 API(비밀번호 변경, 로그아웃)만 쓴다.

    get_current_account 와 같고, 비밀번호를 바꿔야 하는 계정과
    2차 인증을 등록하지 않은 관리자도 통과시킨다.
    """
    return await service.authenticate(
        credentials.credentials if credentials else None,
        is_password_change_allowed=True,
        is_totp_setup_allowed=True,
    )


async def get_current_admin(
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
) -> CurrentAccount:
    """관리자 로그인 사용자. 관리자만 쓰는 모든 API 가 이 의존성을 쓴다 (AC-03, UC-01).

    get_current_account 와 같고, 병원 담당자면 403 FORBIDDEN.
    """
    if current_account.account_type != AccountType.ADMIN:
        raise AdminRequiredError()
    return current_account
