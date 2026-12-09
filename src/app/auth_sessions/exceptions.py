from app.core.exceptions import ConflictError, ForbiddenError, UnauthorizedError


class LoginFailedError(UnauthorizedError):
    """없는 아이디와 틀린 비밀번호를 구분하지 않는다 (보안 준수 기준 LG-01)."""

    code = "LOGIN_FAILED"
    message = "아이디 또는 비밀번호가 맞지 않습니다."


class AccountStoppedError(ForbiddenError):
    """비밀번호가 맞을 때만 알린다. 계정이 있는지 새지 않게 한다."""

    code = "ACCOUNT_STOPPED"
    message = "사용이 중지된 계정입니다. 관리자에게 문의해 주세요."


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


class SessionReplacedError(UnauthorizedError):
    """같은 계정이 다른 곳에서 새로 로그인해 이 세션이 끝났다. 다시 로그인해야 한다."""

    code = "SESSION_REPLACED"
    message = "다른 곳에서 로그인되어 이 로그인은 끝났습니다. 다시 로그인해 주세요."
