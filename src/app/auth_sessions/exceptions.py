from datetime import datetime

from app.core.exceptions import (
    ApiError,
    BusinessRuleError,
    ConflictError,
    ForbiddenError,
    UnauthorizedError,
)
from app.lib.timezones import to_kst


class LoginFailedError(UnauthorizedError):
    """없는 아이디와 틀린 비밀번호를 구분하지 않는다 (보안 준수 기준 LG-01)."""

    code = "LOGIN_FAILED"
    message = "아이디 또는 비밀번호가 맞지 않습니다."


class AccountStoppedError(ForbiddenError):
    """비밀번호가 맞을 때만 알린다. 계정이 있는지 새지 않게 한다."""

    code = "ACCOUNT_STOPPED"
    message = "사용이 중지된 계정입니다. 관리자에게 문의해 주세요."


class AccountInactiveError(ForbiddenError):
    """오래 로그인하지 않아 막힌 계정이다 (AC-05). 관리자가 차단을 풀어야 로그인할 수 있다.

    중지된 계정처럼 비밀번호가 맞을 때만 알린다. 계정이 있는지 새지 않게 한다.
    """

    code = "ACCOUNT_INACTIVE"
    message = "오래 사용하지 않아 잠긴 계정입니다. 관리자에게 문의해 주세요."


class AdminRequiredError(ForbiddenError):
    """관리자만 쓰는 API 를 병원 담당자가 불렀다 (보안 준수 기준 AC-03, UC-01)."""

    message = "관리자만 쓸 수 있습니다."


class UnauthenticatedError(UnauthorizedError):
    """액세스 토큰이 없거나, 틀렸거나, 끝났거나, 그 세션이 끝났다. 토큰을 갱신하고 다시 요청한다."""

    code = "UNAUTHENTICATED"
    message = "로그인이 필요합니다."


class SessionExpiredError(UnauthorizedError):
    """리프레시 토큰으로 갱신할 수 없다. 다시 로그인해야 한다."""

    code = "SESSION_EXPIRED"
    message = "로그인 시간이 끝났습니다. 다시 로그인해 주세요."


class DuplicateSessionError(ConflictError):
    """이미 끝나지 않은 세션이 있다 (SS-02).

    사용자가 확인하면 화면이 end_previous_session=true 로 다시 로그인한다.

    비밀번호가 맞을 때만 알린다. 누가 로그인해 있는지 새지 않게 한다.
    """

    code = "DUPLICATE_SESSION"
    message = "이미 다른 곳에서 로그인되어 있습니다. 계속하면 이전 로그인이 끝납니다."


class RefreshSessionEndedError(ApiError):
    """토큰 갱신·연장이 실패했고, 이 리프레시 토큰으로는 다시 해도 되지 않는다 (SS-05).

    이 예외의 응답은 리프레시 토큰 쿠키를 지운다 (router.py 의 핸들러).
    화면 스크립트는 HttpOnly 쿠키를 지울 수 없어서, 서버가 지우지 않으면
    새로고침할 때마다 같은 쿠키로 갱신해 같은 오류를 받는다.

    직접 raise 하지 않는다. 코드·문구는 함께 상속한 예외의 것을 쓴다.
    """


class SessionReplacedError(RefreshSessionEndedError, UnauthorizedError):
    """같은 계정이 다른 곳에서 새로 로그인해 이 세션이 끝났다. 다시 로그인해야 한다."""

    code = "SESSION_REPLACED"
    message = "다른 곳에서 로그인되어 이 로그인은 끝났습니다. 다시 로그인해 주세요."


class RefreshSessionExpiredError(RefreshSessionEndedError, SessionExpiredError):
    """갱신·연장할 세션이 없거나 끝났다. 쿠키를 지운다.

    같은 토큰으로 동시에 갱신하다 진 요청은 이 예외가 아니라 SessionExpiredError 를 쓴다.
    먼저 성공한 요청이 준 새 쿠키를 지우지 않게 한다.
    """


class RefreshAccountStoppedError(RefreshSessionEndedError, AccountStoppedError):
    """갱신·연장하려는 계정이 사용 중지되었다. 쿠키를 지운다."""


class LoginLockedError(ForbiddenError):
    """로그인 실패가 반복되어 잠겼다. 풀리는 시각까지 맞는 비밀번호도 거절한다 (LG-02).

    입력한 아이디 기준으로 잠그므로 없는 아이디도 똑같이 잠긴다. 계정이 있는지 새지 않는다.
    """

    code = "LOGIN_LOCKED"
    message = "로그인에 여러 번 실패해 잠시 로그인할 수 없습니다. 잠시 뒤 다시 시도해 주세요."

    def __init__(self, locked_until: datetime) -> None:
        # 화면이 "○시 ○분 이후 다시 시도" 로 안내할 수 있게 풀리는 시각을 준다.
        super().__init__(
            details=[{"locked_until": to_kst(locked_until).isoformat(timespec="seconds")}]
        )


class TotpSetupRequiredError(ForbiddenError):
    """2차 인증을 등록하지 않은 관리자다 (LG-03).

    등록(2차 인증 등록 준비·확정)과 로그아웃 말고는 아무 API 도 쓸 수 없다.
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

    화면은 번호 입력란을 보여 주고, 같은 아이디·비밀번호에 totp_code 를 붙여 다시 로그인한다.
    """

    code = "TOTP_REQUIRED"
    message = "2차 인증 번호를 입력해 주세요."


class TotpInvalidError(UnauthorizedError):
    """2차 인증 번호가 틀렸거나 이미 쓴 번호다. 로그인 실패로 세어 잠금에 들어간다 (LG-02)."""

    code = "TOTP_INVALID"
    message = "2차 인증 번호가 맞지 않습니다. 앱에 표시된 새 번호를 입력해 주세요."


class CurrentPasswordMismatchError(BusinessRuleError):
    """비밀번호 변경에서 현재 비밀번호가 틀렸다 (PW-04). 로그인 실패와 같은 횟수로 센다 (LG-02).

    로그인은 되어 있으므로 401 이 아니라 422 로 준다. 401 은 화면이 토큰 갱신으로 처리한다.
    """

    code = "CURRENT_PASSWORD_MISMATCH"
    message = "현재 비밀번호가 맞지 않습니다."


class PasswordChangeRequiredError(ForbiddenError):
    """비밀번호를 바꿔야 하는 계정이다 (초기화된 계정, PW-05).

    비밀번호 변경과 로그아웃 말고는 아무 API 도 쓸 수 없다. 2차 인증 등록보다 먼저 한다.
    화면은 이 코드를 받으면 비밀번호 변경 화면으로 보낸다.
    """

    code = "PASSWORD_CHANGE_REQUIRED"
    message = "비밀번호를 먼저 바꿔 주세요."
