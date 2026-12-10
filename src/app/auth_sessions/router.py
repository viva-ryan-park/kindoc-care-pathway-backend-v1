from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response, status

from app.auth_sessions.dependencies import get_auth_session_service, get_current_account
from app.auth_sessions.schemas import (
    ClientInfo,
    CurrentAccount,
    IssuedTokens,
    LoginRequest,
    TokenResponse,
)
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings, get_settings
from app.core.responses import ApiResponse, ok

router = APIRouter(prefix="/auth", tags=["로그인"])

# 리프레시 토큰 쿠키. 화면 스크립트가 읽을 수 없고(HttpOnly), 로그인 API 경로에만 실린다 (SS-05).
REFRESH_COOKIE_NAME = "pathway_refresh_token"
_REFRESH_COOKIE_PATH = "/api/v1/auth"
_USER_AGENT_MAX_LENGTH = 255

type RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)]


@router.post(
    "/login",
    response_model=ApiResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
    summary="로그인",
)
async def login(
    request: LoginRequest,
    http_request: Request,
    response: Response,
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[TokenResponse]:
    """아이디나 비밀번호가 틀리면 401 LOGIN_FAILED, 중지된 계정이면 403 ACCOUNT_STOPPED.

    실패가 반복되어 잠기면 403 LOGIN_LOCKED. details 의 locked_until 에 풀리는 시각이 있다.

    이미 로그인된 곳이 있으면 409 DUPLICATE_SESSION. 사용자가 확인하면 end_previous_session=true 로
    다시 보낸다. 그러면 이전 로그인을 끝내고 로그인한다.

    리프레시 토큰은 Set-Cookie 로 준다.
    """
    tokens = await service.login(request, _client_info(http_request))
    _set_refresh_cookie(response, tokens, settings)
    return ok(tokens.response)


@router.post(
    "/refresh",
    response_model=ApiResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
    summary="액세스 토큰 갱신",
)
async def refresh(
    http_request: Request,
    response: Response,
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    refresh_token: RefreshCookie = None,
) -> ApiResponse[TokenResponse]:
    """리프레시 토큰 쿠키로 새 액세스 토큰을 준다. 리프레시 토큰도 새로 바꾼다.

    세션이 끝났거나 쿠키가 없으면 401 SESSION_EXPIRED — 다시 로그인한다.
    다른 곳에서 로그인해 이 세션이 끝났으면 401 SESSION_REPLACED — 그 사실을 알리고 다시 로그인한다.
    """
    tokens = await service.refresh(refresh_token, _client_info(http_request))
    _set_refresh_cookie(response, tokens, settings)
    return ok(tokens.response)


@router.post(
    "/extend",
    response_model=ApiResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
    summary="로그인 연장",
)
async def extend(
    http_request: Request,
    response: Response,
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    refresh_token: RefreshCookie = None,
) -> ApiResponse[TokenResponse]:
    """로그인이 끝나는 시각을 지금부터 세션 시간(3시간)만큼 늘린다.

    사용자가 연장 안내에서 확인할 때만 부른다. 리프레시 토큰도 새로 바꾼다.

    오류는 토큰 갱신과 같다 (SESSION_EXPIRED, SESSION_REPLACED, ACCOUNT_STOPPED).
    """
    tokens = await service.extend(refresh_token, _client_info(http_request))
    _set_refresh_cookie(response, tokens, settings)
    return ok(tokens.response)


@router.post(
    "/logout",
    response_model=ApiResponse[None],
    status_code=status.HTTP_200_OK,
    summary="로그아웃",
)
async def logout(
    http_request: Request,
    response: Response,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[None]:
    """세션을 끝내고 리프레시 토큰 쿠키를 지운다. 이 세션의 액세스 토큰은 바로 거절된다."""
    await service.logout(current_account, _client_info(http_request))
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return ok(None)


def _client_info(http_request: Request) -> ClientInfo:
    user_agent = http_request.headers.get("user-agent")
    return ClientInfo(
        ip_address=http_request.client.host if http_request.client else None,
        user_agent=user_agent[:_USER_AGENT_MAX_LENGTH] if user_agent else None,
    )


def _set_refresh_cookie(response: Response, tokens: IssuedTokens, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        tokens.refresh_token,
        max_age=tokens.refresh_cookie_max_age,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )
