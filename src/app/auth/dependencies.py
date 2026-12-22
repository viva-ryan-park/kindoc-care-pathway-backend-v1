from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.accounts.dependencies import get_account_service
from app.accounts.service import AccountService
from app.audit_logs.dependencies import get_audit_log_service
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.auth.service import AuthService
from app.core.config import Settings, get_settings
from app.core.context import get_client_ip
from app.login_locks.dependencies import get_login_lock_service
from app.login_locks.service import LoginLockService

# 헤더가 없을 때 FastAPI 기본 403 대신 우리 401(UNAUTHENTICATED)을 내려고 auto_error=False.
_bearer = HTTPBearer(auto_error=False, description="로그인으로 받은 액세스 토큰")


def get_auth_service(
    account_service: Annotated[AccountService, Depends(get_account_service)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
    login_lock_service: Annotated[LoginLockService, Depends(get_login_lock_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthService:
    return AuthService(account_service, audit_service, login_lock_service, settings)


def get_client_info(request: Request) -> ClientInfo:
    """요청을 보낸 곳. IP 는 미들웨어가 정한 값을 쓴다."""
    return ClientInfo(ip_address=get_client_ip(), user_agent=request.headers.get("user-agent"))


async def get_current_account_before_password_change(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentAccount:
    """로그인한 계정. 비밀번호를 바꿔야 하는 계정도 막지 않는다.

    비밀번호 변경, 로그아웃, 내 정보처럼 비밀번호를 바꾸기 전에도 써야 하는 API 만 쓴다.
    확인에 실패하면 401 UNAUTHENTICATED. 화면은 토큰을 갱신하고 다시 요청한다.
    """
    return await service.authenticate(credentials.credentials if credentials else None, client)


async def get_current_account_before_totp_setup(
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentAccount:
    """로그인한 계정. 2차 인증을 등록해야 하는 관리자도 막지 않는다.

    2차 인증 등록 API 만 쓴다. 비밀번호 변경이 먼저라,
    비밀번호를 바꿔야 하는 계정이면 403 PASSWORD_CHANGE_REQUIRED.
    """
    service.ensure_password_changed(current_account)
    return current_account


async def get_current_account(
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_totp_setup)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentAccount:
    """로그인한 계정. 로그인이 필요한 API 는 기본으로 이 의존성을 쓴다.

    확인에 실패하면 401 UNAUTHENTICATED. 화면은 토큰을 갱신하고 다시 요청한다.
    비밀번호를 바꿔야 하는 계정이면 403 PASSWORD_CHANGE_REQUIRED,
    그다음 2차 인증을 등록해야 하는 관리자면 403 TOTP_SETUP_REQUIRED.
    """
    service.ensure_totp_set_up(current_account)
    return current_account


async def get_current_admin(
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentAccount:
    """로그인한 관리자. 관리자만 쓰는 API 가 이 의존성을 쓴다.

    get_current_account 를 통과한 뒤(비밀번호를 바꿔야 하면 그쪽 403 이 먼저),
    병원 담당자면 403 ADMIN_REQUIRED.
    """
    service.ensure_admin(current_account)
    return current_account


async def get_current_account_manager(
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> CurrentAccount:
    """계정 관리 권한이 있는 관리자. 계정 만들기·고치기·초기화·잠금 풀기 API 가 쓴다.

    get_current_admin 을 통과한 뒤(병원 담당자면 그쪽 403 이 먼저),
    계정 관리 권한이 없으면 403 ACCOUNT_MANAGER_REQUIRED.
    """
    service.ensure_account_manager(current_account)
    return current_account
