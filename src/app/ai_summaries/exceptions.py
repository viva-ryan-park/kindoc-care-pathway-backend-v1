from app.core.exceptions import (
    BadGatewayError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.integrations.innerpink.callbacks import InnerpinkCallbackError

# AI 콜백 오류는 AI 서버와 맞춘 코드·본문이다 (ADR 0022). msg 문구는 확인 필요.


class AiCallbackUnauthorizedError(InnerpinkCallbackError):
    """콜백 키가 없거나 틀림. 관리자 토큰으로는 부를 수 없다."""

    status_code = 401
    code = "4010001"
    msg = "API Agent 인증에 실패했습니다."


class AiCallbackResultNotFoundError(InnerpinkCallbackError):
    """검진 결과 키에 맞는 검진 결과가 없음. detail 은 "검진결과 KEY: {키}"."""

    status_code = 404
    code = "4040047"
    msg = "검진결과를 찾을 수 없습니다."


class AiCallbackSmallCheckupNotFoundError(InnerpinkCallbackError):
    """판정 결과의 소검사 코드가 없음. detail 은 없는 코드 목록을 적는다."""

    status_code = 404
    code = "4040012"
    msg = "소검사를 찾을 수 없습니다."


class AiSummaryResultNotFoundError(NotFoundError):
    """다시 판정할 검진 결과가 없음. 검진 결과 상세와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class AiSummaryAccessDeniedError(ForbiddenError):
    """다룰 수 없는 센터의 결과. 등록·상세의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class AiEvaluationRegenerateNotAllowedError(ConflictError):
    """확정한 검사나 발송 결과를 기다리는 예약이 있으면 유소견을 다시 판정하지 않는다."""

    code = "AI_EVALUATION_REGENERATE_NOT_ALLOWED"
    message = "지금은 유소견을 다시 판정할 수 없습니다."


class AiEvaluationRequestFailedError(BadGatewayError):
    """AI 서버에 재판정 요청을 보내지 못함. 요청 전 상태로 되돌린다."""

    code = "AI_EVALUATION_REQUEST_FAILED"
    message = "AI 서버에 요청하지 못했습니다. 잠시 뒤 다시 시도해 주세요."
