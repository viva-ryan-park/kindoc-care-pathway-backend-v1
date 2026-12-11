from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.auth.dependencies import get_auth_service
from app.auth.schemas import ClientInfo, LoginRequest, LoginResponse, LoginResult
from app.auth.service import AuthService
from app.core.config import Settings, get_settings
from app.core.context import get_client_ip
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/auth", tags=["로그인"])

# 리프레시 토큰 쿠키. 화면 스크립트가 읽을 수 없고(HttpOnly), 로그인 API 경로에만 실린다.
REFRESH_COOKIE_NAME = "pathway_refresh_token"
_REFRESH_COOKIE_PATH = "/api/v1/auth"


@router.post(
    "/login",
    response_model=ApiResponse[LoginResponse],
    status_code=status.HTTP_200_OK,
    summary="로그인",
)
async def login(
    request: LoginRequest,
    http_request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[LoginResponse]:
    """없는 아이디이거나 비밀번호가 틀리면 401 LOGIN_FAILED.

    사용이 중지된 계정이면 403 ACCOUNT_STOPPED.

    이미 로그인된 곳이 있으면 409 DUPLICATE_SESSION. 사용자가 확인하면 is_force=true 로 다시 보낸다.

    리프레시 토큰은 Set-Cookie 로 준다.
    """
    result = await service.login(request, _client_info(http_request))
    _set_refresh_cookie(response, result, settings)
    return ok(result.response)


def _client_info(http_request: Request) -> ClientInfo:
    return ClientInfo(ip_address=get_client_ip(), user_agent=http_request.headers.get("user-agent"))


def _set_refresh_cookie(response: Response, result: LoginResult, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        result.refresh_token,
        max_age=result.refresh_cookie_max_age,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )
