from typing import Annotated, cast

from fastapi import APIRouter, Cookie, Depends, Request, Response, status

from app.auth.dependencies import (
    get_auth_service,
    get_client_info,
    get_current_account_before_password_change,
    get_current_account_before_totp_setup,
)
from app.auth.exceptions import RefreshCookieClearedError
from app.auth.schemas import (
    ClientInfo,
    CurrentAccount,
    LoginRequest,
    LoginResponse,
    PasswordChangeRequest,
    TokenRefreshResponse,
    TotpConfirmRequest,
    TotpSetupResponse,
)
from app.auth.service import AuthService
from app.core.config import Settings, get_settings
from app.core.exceptions import api_error_response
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
    client: Annotated[ClientInfo, Depends(get_client_info)],
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[LoginResponse]:
    """없는 아이디이거나 비밀번호가 틀리면 401 LOGIN_FAILED.

    사용이 중지된 계정이면 403 ACCOUNT_STOPPED.

    오래 접속하지 않아 막힌 계정이면 403 ACCOUNT_INACTIVE. 관리자가 풀어야 한다.

    2차 인증을 등록한 계정이면 비밀번호가 맞은 뒤 번호를 확인한다.
    - 번호를 보내지 않았으면 401 TOTP_REQUIRED. 번호 입력란을 보여 주고 totpCode 를 붙여 다시 보낸다
    - 번호가 틀렸거나 이미 쓴 번호면 401 TOTP_INVALID. 로그인 실패로 세어 잠금이 걸릴 수 있다

    이미 로그인된 곳이 있으면 409 DUPLICATE_SESSION. 사용자가 확인하면 is_force=true 로 다시 보낸다.
    같은 번호를 다시 보내도 된다.

    isTotpSetupRequired 가 참이면 2차 인증을 등록해야 다른 API 를 쓸 수 있다.

    리프레시 토큰은 Set-Cookie 로 준다.
    """
    result = await service.login(request, client)
    _set_refresh_cookie(response, result.refresh_token, result.refresh_cookie_max_age, settings)
    return ok(result.response)


@router.post(
    "/refresh",
    response_model=ApiResponse[TokenRefreshResponse],
    status_code=status.HTTP_200_OK,
    summary="토큰 갱신",
)
async def refresh(
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> ApiResponse[TokenRefreshResponse]:
    """본문 없이 보낸다. 리프레시 토큰은 쿠키로 받고, 새 리프레시 토큰도 Set-Cookie 로 준다.

    - 401 SESSION_EXPIRED: 리프레시 토큰이 끝났거나, 쿠키가 없거나, 로그아웃한 뒤
    - 401 INVALID_TOKEN: 리프레시 토큰이 틀림
    - 401 SESSION_REPLACED: 다른 곳에서 로그인했거나 다른 탭이 먼저 갱신함. 한 번 더 갱신해 본다.
      그래도 같으면 다른 곳에서 로그인한 것이다. DELETE /auth/refresh-cookie 로 쿠키를 지운다
    - 403 ACCOUNT_STOPPED: 사용이 중지된 계정
    - 403 ACCOUNT_INACTIVE: 오래 접속하지 않아 막힌 계정

    SESSION_REPLACED 를 뺀 실패 응답은 리프레시 토큰 쿠키를 지운다.
    """
    result = await service.refresh(refresh_token, client)
    _set_refresh_cookie(response, result.refresh_token, result.refresh_cookie_max_age, settings)
    return ok(result.response)


@router.post(
    "/restore",
    response_model=ApiResponse[TokenRefreshResponse],
    status_code=status.HTTP_200_OK,
    summary="로그인 되살리기",
)
async def restore(
    service: Annotated[AuthService, Depends(get_auth_service)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> ApiResponse[TokenRefreshResponse]:
    """새로고침한 화면이 본문 없이 부른다. 쿠키의 리프레시 토큰으로 새 액세스 토큰만 준다.

    로그인을 늘리지 않는다. 새 액세스 토큰은 지금 리프레시 토큰과 같은 시각에 끝나고
    리프레시 토큰 쿠키는 그대로다. 늘리려면 POST /auth/refresh ([로그인 연장]).

    실패 응답은 POST /auth/refresh 와 같다.
    SESSION_REPLACED 를 뺀 실패 응답은 리프레시 토큰 쿠키를 지운다.
    """
    return ok(await service.restore(refresh_token, client))


@router.post(
    "/logout",
    response_model=ApiResponse[None],
    status_code=status.HTTP_200_OK,
    summary="로그아웃",
)
async def logout(
    response: Response,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[None]:
    """로그인을 끝내고 리프레시 토큰 쿠키를 지운다. 갖고 있던 액세스 토큰도 바로 거절된다.

    액세스 토큰이 맞지 않으면 401 UNAUTHENTICATED.
    """
    await service.logout(current_account, client)
    _delete_refresh_cookie(response, settings)
    return ok(None)


@router.delete(
    "/refresh-cookie",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="리프레시 토큰 쿠키 지우기",
)
async def delete_refresh_cookie(settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    """이 브라우저의 리프레시 토큰 쿠키만 지운다. 로그인하지 않아도 부를 수 있다.

    토큰 갱신이 두 번 SESSION_REPLACED 로 실패해,
    화면이 다른 곳에서 로그인한 것으로 확정했을 때 부른다.
    SESSION_REPLACED 는 다른 탭이 먼저 갱신한 경우와 구분할 수 없어
    갱신 API 가 쿠키를 지우지 않는다.

    세션·계정·감사 기록은 바꾸지 않는다.
    """
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _delete_refresh_cookie(response, settings)
    return response


@router.post(
    "/password",
    response_model=ApiResponse[LoginResponse],
    status_code=status.HTTP_200_OK,
    summary="비밀번호 변경",
)
async def change_password(
    request: PasswordChangeRequest,
    response: Response,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_password_change)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AuthService, Depends(get_auth_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[LoginResponse]:
    """로그인한 본인의 비밀번호를 바꾼다. 응답은 로그인과 같다.

    새 리프레시 토큰은 Set-Cookie 로 준다.

    바꾸면 갖고 있던 액세스·리프레시 토큰은 더 쓸 수 없다. 응답의 새 토큰을 쓴다.

    - 400 VALIDATION_ERROR: 새 비밀번호가 작성 규칙(8~64자, 영문·숫자·특수문자 각 1개 이상)과 다름
    - 400 CURRENT_PASSWORD_MISMATCH: 현재 비밀번호가 틀림
    - 422 PASSWORD_REUSED: 새 비밀번호가 현재 또는 최근에 쓴 비밀번호와 같음
    - 401 UNAUTHENTICATED: 액세스 토큰이 맞지 않음
    """
    result = await service.change_password(current_account, request, client)
    _set_refresh_cookie(response, result.refresh_token, result.refresh_cookie_max_age, settings)
    return ok(result.response)


@router.post(
    "/totp/setup",
    response_model=ApiResponse[TotpSetupResponse],
    status_code=status.HTTP_200_OK,
    summary="2차 인증 등록 준비",
)
async def start_totp_setup(
    response: Response,
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_totp_setup)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ApiResponse[TotpSetupResponse]:
    """새 비밀값과 OTP 앱 등록 주소를 준다. 서버는 아직 아무것도 저장하지 않는다.

    화면은 등록 주소로 QR 코드를 보여 주고, 사용자가 앱에 표시된 번호를 입력하면
    받은 비밀값과 그 번호를 2차 인증 등록 확정으로 보낸다.
    관리자는 필수, 병원 담당자는 원하면 등록한다.

    - 409 TOTP_ALREADY_REGISTERED: 이미 등록함
    - 403 PASSWORD_CHANGE_REQUIRED: 비밀번호를 바꿔야 함 (비밀번호 변경이 먼저)
    - 401 UNAUTHENTICATED: 액세스 토큰이 맞지 않음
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
    current_account: Annotated[CurrentAccount, Depends(get_current_account_before_totp_setup)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> ApiResponse[None]:
    """번호가 맞으면 2차 인증을 등록한다. 다음 로그인부터 번호를 함께 입력한다.

    - 400 VALIDATION_ERROR: 비밀값이나 번호의 모양이 틀림
    - 422 TOTP_CONFIRM_FAILED: 번호가 맞지 않음 (저장하지 않는다)
    - 409 TOTP_ALREADY_REGISTERED: 이미 등록함
    - 403 PASSWORD_CHANGE_REQUIRED: 비밀번호를 바꿔야 함
    - 401 UNAUTHENTICATED: 액세스 토큰이 맞지 않음
    """
    await service.confirm_totp(current_account, request, client)
    return ok(None)


async def handle_refresh_cookie_cleared(_request: Request, error: Exception) -> Response:
    """갱신이 다시 해도 되지 않게 실패하면 리프레시 토큰 쿠키를 지운다.

    예외가 라우터를 빠져나가면 라우터의 response 는 버려지므로 예외 핸들러에서 지운다.
    main.py 에서 RefreshCookieClearedError 에만 등록한다.
    """
    # 등록한 예외로만 불린다. Starlette 의 핸들러 타입이 Exception 이라 여기서 좁힌다.
    response = api_error_response(cast(RefreshCookieClearedError, error))
    _delete_refresh_cookie(response, get_settings())
    return response


def _set_refresh_cookie(
    response: Response, refresh_token: str, max_age: int, settings: Settings
) -> None:
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        refresh_token,
        max_age=max_age,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def _delete_refresh_cookie(response: Response, settings: Settings) -> None:
    # 넣을 때와 이름·경로·속성이 같아야 브라우저가 같은 쿠키로 보고 지운다.
    response.delete_cookie(
        REFRESH_COOKIE_NAME,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )
