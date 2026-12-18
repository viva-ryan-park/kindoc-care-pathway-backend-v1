from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError


class AiCallbackUnauthorizedError(UnauthorizedError):
    """콜백 키가 없거나 틀림. 관리자 토큰으로는 부를 수 없다 (2026-12-18 결정)."""

    code = "AI_CALLBACK_UNAUTHORIZED"
    message = "AI 서버 인증에 실패했습니다."


class AiSummaryResultNotFoundError(NotFoundError):
    """검진 결과 키에 맞는 검진 결과가 없음. 검진 결과 상세와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class AiSummaryNotRequestedError(ConflictError):
    """소견생성중·소견생성실패가 아닌 결과에 콜백이 옴. 상태를 바꾸지 않는다 (2026-12-18 결정)."""

    code = "AI_SUMMARY_NOT_REQUESTED"
    message = "AI 소견을 요청한 상태가 아닙니다."
