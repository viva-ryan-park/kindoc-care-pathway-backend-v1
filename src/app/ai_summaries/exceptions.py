from app.core.exceptions import (
    BadGatewayError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)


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


class AiSummaryAccessDeniedError(ForbiddenError):
    """다룰 수 없는 센터의 결과. 등록·상세·확정의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class AiSummaryRegenerateNotAllowedError(ConflictError):
    """종합소견 확정이거나, 소견생성중·등록완료가 기다리는 시간 안 (2026-12-18 결정)."""

    code = "AI_SUMMARY_REGENERATE_NOT_ALLOWED"
    message = "지금은 종합소견을 다시 만들 수 없습니다."


class AiSummaryRequestFailedError(BadGatewayError):
    """AI 서버에 재생성 요청을 보내지 못함. 상태는 바꾸지 않는다 (2026-12-18 결정)."""

    code = "AI_SUMMARY_REQUEST_FAILED"
    message = "AI 서버에 요청하지 못했습니다. 잠시 뒤 다시 시도해 주세요."
