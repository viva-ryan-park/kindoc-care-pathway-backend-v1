from app.core.exceptions import (
    ApiError,
    BadRequestError,
    BusinessRuleError,
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)


class LoginFailedError(UnauthorizedError):
    """없는 이메일과 틀린 비밀번호를 같은 오류로 알린다. 계정이 있는지 드러나지 않게 한다."""

    code = "LOGIN_FAILED"
    message = "가입되지 않은 아이디이거나, 잘못된 비밀번호입니다."


class AccountStoppedError(ForbiddenError):
    """비밀번호가 맞을 때만 알린다. 틀린 비밀번호로 계정 상태를 알 수 없게 한다."""

    code = "ACCOUNT_STOPPED"
    message = "사용이 중지된 계정입니다. 관리자에게 문의해 주세요."


class AccountInactiveError(ForbiddenError):
    """오래 접속하지 않아 막힌 계정이다 (보안 점검표 AC-05). 관리자가 풀어야 한다.

    비밀번호가 맞을 때만 알린다. 틀린 비밀번호로 계정 상태를 알 수 없게 한다.
    """

    code = "ACCOUNT_INACTIVE"
    message = "장기간 사용하지 않아 이용이 제한된 계정입니다. 관리자에게 문의해 주세요."


class LoginLockedError(BusinessRuleError):
    """로그인 실패가 몰려 잠시 잠겼다. 풀릴 때까지 맞는 비밀번호도 거절한다.

    IP별 잠금인지 아이디 잠금인지 알리지 않는다.
    없는 아이디도 똑같이 잠겨 계정이 있는지 드러나지 않는다.
    화면이 "N분 후 다시 시도" 로 안내할 수 있게 남은 분을 준다.
    """

    code = "LOGIN_LOCKED"
    message = "로그인 시도가 너무 많습니다. 잠시 후 다시 시도해 주세요."

    def __init__(self, retry_after_minutes: int) -> None:
        # details 는 스키마가 아닌 dict 라 자동으로 camelCase 가 되지 않는다.
        # 키를 camelCase 로 적는다.
        super().__init__(details=[{"retryAfterMinutes": retry_after_minutes}])


class AccountLockedError(BusinessRuleError):
    """로그인 실패가 쌓여 관리자가 풀 때까지 잠겼다. 맞는 비밀번호도 거절한다.

    없는 아이디도 똑같이 잠겨 계정이 있는지 드러나지 않는다.
    """

    code = "ACCOUNT_LOCKED"
    message = "로그인 실패가 반복되어 계정이 잠겼습니다. 관리자에게 문의해 주세요."


class DuplicateSessionError(ConflictError):
    """이미 로그인된 곳이 있다. 사용자가 확인하면 화면이 is_force=true 로 다시 로그인한다."""

    code = "DUPLICATE_SESSION"
    message = "이미 로그인된 세션이 존재합니다."


class RefreshCookieClearedError(ApiError):
    """토큰 갱신이 실패했고, 이 리프레시 토큰으로는 다시 해도 되지 않는다.

    이 예외의 응답은 리프레시 토큰 쿠키를 지운다 (router.py 의 handle_refresh_cookie_cleared).
    화면 스크립트는 HttpOnly 쿠키를 지울 수 없어서, 서버가 지우지 않으면
    새로고침할 때마다 같은 쿠키로 갱신해 같은 오류를 받는다.

    직접 raise 하지 않는다. 코드·문구는 함께 상속한 예외의 것을 쓴다.
    """


class SessionExpiredError(RefreshCookieClearedError, UnauthorizedError):
    """리프레시 토큰이 끝났거나, 쿠키가 없거나, 로그아웃한 뒤다. 다시 로그인해야 한다."""

    code = "SESSION_EXPIRED"
    message = "세션이 만료되었습니다. 다시 로그인해 주세요."


class SessionTokenInvalidError(RefreshCookieClearedError, UnauthorizedError):
    """리프레시 토큰의 서명이나 형식이 틀렸거나, 토큰의 계정이 없다."""

    code = "INVALID_TOKEN"
    message = "유효하지 않은 토큰입니다."


class SessionReplacedError(UnauthorizedError):
    """계정에 저장된 리프레시 토큰이 다른 것으로 바뀌었다.

    다른 곳에서 is_force 로 로그인했거나, 같은 브라우저의 다른 탭이 먼저 갱신했다.
    화면은 한 번 더 갱신해 본다. 다른 탭이 먼저 갱신한 경우라면 새 쿠키로 성공한다.

    쿠키를 지우지 않는다. 두 경우를 서버가 구분할 수 없는데, 다른 탭이 먼저 갱신했다면
    브라우저에는 그 탭이 받은 새 쿠키가 있어 지우면 멀쩡한 로그인이 끊긴다.
    """

    code = "SESSION_REPLACED"
    message = "다른 기기에서 로그인되어 로그아웃되었습니다."


class RefreshAccountStoppedError(RefreshCookieClearedError, ForbiddenError):
    """갱신하려는 계정의 사용이 중지됐다. 맞는 리프레시 토큰을 가진 사람에게만 알린다.

    로그인의 사용 중지(AccountStoppedError)와 코드·문구가 같다.
    """

    code = "ACCOUNT_STOPPED"
    message = "사용이 중지된 계정입니다. 관리자에게 문의해 주세요."


class RefreshAccountInactiveError(RefreshCookieClearedError, ForbiddenError):
    """갱신하려는 계정이 오래 접속하지 않아 막혔다. 맞는 리프레시 토큰을 가진 사람에게만 알린다.

    로그인의 미사용 차단(AccountInactiveError)과 코드·문구가 같다.
    """

    code = "ACCOUNT_INACTIVE"
    message = "장기간 사용하지 않아 이용이 제한된 계정입니다. 관리자에게 문의해 주세요."


class UnauthenticatedError(UnauthorizedError):
    """액세스 토큰이 없거나, 틀렸거나, 끝났거나, 그 로그인이 끝났거나, 사용이 중지된 계정이다.

    이유를 나누지 않는다. 화면은 토큰을 갱신해 보고, 갱신 응답의 오류 코드로 이유를 안다.
    """

    code = "UNAUTHENTICATED"
    message = "로그인이 필요합니다."


class PasswordChangeRequiredError(ForbiddenError):
    """비밀번호를 바꿔야 하는 계정이다 (관리자가 만들었거나 초기화한 계정).

    비밀번호 변경·로그아웃·내 정보 말고는 바꾸기 전까지 쓸 수 없다.
    """

    code = "PASSWORD_CHANGE_REQUIRED"
    message = "비밀번호를 변경한 뒤 이용할 수 있습니다."


class AdminRequiredError(ForbiddenError):
    """관리자만 쓰는 API 를 병원 담당자가 불렀다."""

    code = "ADMIN_REQUIRED"
    message = "관리자 권한이 없습니다."


class AccountManagerRequiredError(ForbiddenError):
    """계정 관리 권한이 필요한 API 를 그 권한이 없는 관리자가 불렀다."""

    code = "ACCOUNT_MANAGER_REQUIRED"
    message = "계정 관리 권한이 없습니다."


class CurrentPasswordMismatchError(BadRequestError):
    """비밀번호를 바꾸려는데 현재 비밀번호가 틀렸다.

    로그인한 본인의 요청이라 로그인 잠금에는 세지 않는다.
    """

    code = "CURRENT_PASSWORD_MISMATCH"
    message = "현재 비밀번호가 일치하지 않습니다."


class PasswordReusedError(BusinessRuleError):
    """새 비밀번호가 현재 또는 최근 비밀번호와 같다 (설정 password_history_count 개)."""

    code = "PASSWORD_REUSED"
    message = "최근에 사용한 비밀번호는 쓸 수 없습니다."


class TotpSetupRequiredError(ForbiddenError):
    """2차 인증을 등록하지 않은 관리자다 (LG-03).

    2차 인증 등록·비밀번호 변경·로그아웃·내 정보 말고는 쓸 수 없다.
    화면은 이 코드를 받으면 2차 인증 등록 화면으로 보낸다.
    """

    code = "TOTP_SETUP_REQUIRED"
    message = "2차 인증을 먼저 등록해 주세요."


class TotpAlreadyRegisteredError(ConflictError):
    """이미 2차 인증을 등록했다. 다시 등록하려면 다른 관리자가 재설정해야 한다 (LG-05)."""

    code = "TOTP_ALREADY_REGISTERED"
    message = "이미 2차 인증을 등록했습니다. 다시 등록하려면 관리자에게 문의해 주세요."


class TotpConfirmFailedError(BusinessRuleError):
    """등록하려는 비밀값으로 만든 번호와 입력한 번호가 맞지 않다. 등록하지 않았다."""

    code = "TOTP_CONFIRM_FAILED"
    message = "인증 번호가 맞지 않습니다. 앱에 표시된 번호를 다시 입력해 주세요."


class TotpRequiredError(UnauthorizedError):
    """아이디·비밀번호는 맞았고 2차 인증 번호가 필요하다 (LG-03). 토큰은 주지 않았다.

    실패로 세지 않는다. 화면은 번호 입력란을 보여 주고,
    같은 아이디·비밀번호에 totpCode 를 붙여 다시 로그인한다.
    """

    code = "TOTP_REQUIRED"
    message = "2차 인증 번호를 입력해 주세요."


class TotpInvalidError(UnauthorizedError):
    """2차 인증 번호가 틀렸거나 이미 쓴 번호다. 로그인 실패로 세어 잠금에 들어간다 (LG-02)."""

    code = "TOTP_INVALID"
    message = "2차 인증 번호가 맞지 않습니다. 앱에 표시된 새 번호를 입력해 주세요."
