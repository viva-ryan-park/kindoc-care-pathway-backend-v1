from app.core.exceptions import ConflictError, ForbiddenError, UnauthorizedError


class DuplicateSessionError(ConflictError):
    """이미 로그인된 곳이 있다. 사용자가 확인하면 화면이 is_force=true 로 다시 로그인한다."""

    code = "DUPLICATE_SESSION"
    message = "이미 로그인된 세션이 존재합니다."


class SessionExpiredError(UnauthorizedError):
    """리프레시 토큰이 끝났거나, 쿠키가 없거나, 로그아웃한 뒤다. 다시 로그인해야 한다."""

    code = "SESSION_EXPIRED"
    message = "세션이 만료되었습니다. 다시 로그인해 주세요."


class SessionTokenInvalidError(UnauthorizedError):
    """리프레시 토큰의 서명이나 형식이 틀렸거나, 토큰의 계정이 없다."""

    code = "INVALID_TOKEN"
    message = "유효하지 않은 토큰입니다."


class SessionReplacedError(UnauthorizedError):
    """계정에 저장된 리프레시 토큰이 다른 것으로 바뀌었다.

    다른 곳에서 is_force 로 로그인했거나, 같은 브라우저의 다른 탭이 먼저 갱신했다.
    화면은 한 번 더 갱신해 본다. 다른 탭이 먼저 갱신한 경우라면 새 쿠키로 성공한다.
    """

    code = "SESSION_REPLACED"
    message = "다른 기기에서 로그인되어 로그아웃되었습니다."


class UnauthenticatedError(UnauthorizedError):
    """액세스 토큰이 없거나, 틀렸거나, 끝났거나, 그 로그인이 끝났거나, 사용이 중지된 계정이다.

    이유를 나누지 않는다. 화면은 토큰을 갱신해 보고, 갱신 응답의 오류 코드로 이유를 안다.
    """

    code = "UNAUTHENTICATED"
    message = "로그인이 필요합니다."


class AdminRequiredError(ForbiddenError):
    """관리자만 쓰는 API 를 병원 담당자가 불렀다."""

    code = "ADMIN_REQUIRED"
    message = "관리자 권한이 없습니다."
