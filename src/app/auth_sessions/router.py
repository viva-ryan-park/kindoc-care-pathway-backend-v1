from typing import Annotated, cast

from fastapi import APIRouter, Cookie, Depends, Request, Response, status

from app.auth_sessions.dependencies import (
    get_auth_session_service,
    get_current_account_before_password_change,
    get_current_account_before_totp_setup,
)
from app.auth_sessions.exceptions import RefreshSessionEndedError
from app.auth_sessions.schemas import (
    ClientInfo,
    CurrentAccount,
    IssuedTokens,
    LoginRequest,
    PasswordChangeRequest,
    TokenResponse,
    TotpConfirmRequest,
    TotpSetupResponse,
)
from app.auth_sessions.service import AuthSessionService
from app.core.config import Settings, get_settings
from app.core.exceptions import api_error_response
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
    사용이 중지된 계정이면 403 ACCOUNT_STOPPED.

    실패하면 리프레시 토큰 쿠키를 지운다. 다음 새로고침에는 같은 오류 없이 로그인 화면으로 간다.
    같은 쿠키로 동시에 갱신하다 진 요청만은 지우지 않는다 (먼저 받은 새 쿠키를 지키려고).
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

    오류와 쿠키 지우기는 토큰 갱신과 같다 (SESSION_EXPIRED, SESSION_REPLACED, ACCOUNT_STOPPED).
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
    # 비밀번호 변경·2차 인증 등록 화면에서도 로그아웃할 수 있어야 한다.
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[None]:
    """세션을 끝내고 리프레시 토큰 쿠키를 지운다. 이 세션의 액세스 토큰은 바로 거절된다."""
    await service.logout(current_account, _client_info(http_request))
    _delete_refresh_cookie(response, settings)
    return ok(None)


@router.patch(
    "/password",
    response_model=ApiResponse[None],
    status_code=status.HTTP_200_OK,
    summary="비밀번호 변경",
)
async def change_password(
    request: PasswordChangeRequest,
    http_request: Request,
    response: Response,
    # 초기화된 계정과 2차 인증을 아직 등록하지 않은 관리자도 바꿀 수 있어야 한다.
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[None]:
    """현재 비밀번호를 확인하고 새 비밀번호로 바꾼다.

    바꾸면 이 세션을 포함해 이 계정의 로그인이 모두 끝난다. 화면은 다시 로그인하게 한다.

    현재 비밀번호가 틀리면 422 CURRENT_PASSWORD_MISMATCH.
    로그인 실패로 세며, 반복하면 403 LOGIN_LOCKED.
    새 비밀번호가 작성 규칙에 맞지 않으면 422 PASSWORD_POLICY_VIOLATION,
    최근에 쓴 비밀번호면 422 PASSWORD_REUSED.
    """
    await service.change_password(current_account, request, _client_info(http_request))
    _delete_refresh_cookie(response, settings)
    return ok(None)


@router.post(
    "/totp/setup",
    response_model=ApiResponse[TotpSetupResponse],
    status_code=status.HTTP_200_OK,
    summary="2차 인증 등록 준비",
)
async def start_totp_setup(
    response: Response,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_totp_setup)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> ApiResponse[TotpSetupResponse]:
    """새 비밀값과 OTP 앱 등록 주소를 준다. 서버는 아직 아무것도 저장하지 않는다.

    화면은 등록 주소로 QR 코드를 보여 주고, 사용자가 앱에 표시된 번호를 입력하면
    받은 비밀값과 그 번호를 2차 인증 등록 확정으로 보낸다.

    이미 등록했으면 409 TOTP_ALREADY_REGISTERED.
    비밀번호를 바꿔야 하는 계정이면 403 PASSWORD_CHANGE_REQUIRED (비밀번호 변경이 먼저다).
    """
    # 비밀값이 브라우저·중간 캐시에 남지 않게 한다 (LG-04).
    response.headers["Cache-Control"] = "no-store"
    return ok(await service.start_totp_setup(current_account))


@router.post(
    "/totp/confirm",
    response_model=ApiResponse[None],
    status_code=status.HTTP_200_OK,
    summary="2차 인증 등록 확정",
)
async def confirm_totp(
    request: TotpConfirmRequest,
    http_request: Request,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_totp_setup)],
    service: Annotated[AuthSessionService, Depends(get_auth_session_service)],
) -> ApiResponse[None]:
    """번호가 맞으면 2차 인증을 등록한다. 다음 로그인부터 번호를 함께 입력한다.

    번호가 맞지 않으면 422 TOTP_CONFIRM_FAILED (저장하지 않는다).
    이미 등록했으면 409 TOTP_ALREADY_REGISTERED.
    """
    await service.confirm_totp(current_account, request, _client_info(http_request))
    return ok(None)


async def handle_refresh_session_ended(_request: Request, error: Exception) -> Response:
    """갱신·연장이 다시 해도 되지 않게 실패하면 리프레시 토큰 쿠키를 지운다 (SS-05).

    예외가 라우터를 빠져나가면 라우터의 response 는 버려지므로 예외 핸들러에서 지운다.
    main.py 에서 RefreshSessionEndedError 에만 등록한다.
    """
    response = api_error_response(cast(RefreshSessionEndedError, error))
    _delete_refresh_cookie(response, get_settings())
    return response


def _client_info(http_request: Request) -> ClientInfo:
    user_agent = http_request.headers.get("user-agent")
    return ClientInfo(
        ip_address=http_request.client.host if http_request.client else None,
        user_agent=user_agent[:_USER_AGENT_MAX_LENGTH] if user_agent else None,
    )


def _delete_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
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
