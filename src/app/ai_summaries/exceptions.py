from app.core.exceptions import (
    BadGatewayError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.integrations.innerpink.callbacks import InnerpinkCallbackError

# AI 콜백 오류는 기존과 같은 코드·본문이다 (ADR 0022). msg 문구는 기존 DB 에만 있어 확인 필요.


class AiCallbackUnauthorizedError(InnerpinkCallbackError):
    """콜백 키가 없거나 틀림. 관리자 토큰으로는 부를 수 없다 (2026-12-18 결정)."""

    status_code = 401
    code = "4010001"
    msg = "API Agent 인증에 실패했습니다."


class AiCallbackResultNotFoundError(InnerpinkCallbackError):
    """검진 결과 키에 맞는 검진 결과가 없음. detail 은 기존과 같이 "검진결과 KEY: {키}"."""

    status_code = 404
    code = "4040047"
    msg = "검진결과를 찾을 수 없습니다."


class AiPrimarySummaryExistsError(InnerpinkCallbackError):
    """AI 처음 소견이 이미 있는데 처음 소견 콜백이 또 옴. 저장하지 않는다 (기존과 같음)."""

    status_code = 400
    code = "4000206"
    msg = "AI 최초 소견이 이미 존재합니다."


class AiCallbackSmallCheckupNotFoundError(InnerpinkCallbackError):
    """판정 결과의 소검사 코드가 없음. detail 은 기존과 같이 없는 코드 목록을 적는다."""

    status_code = 404
    code = "4040012"
    msg = "소검사를 찾을 수 없습니다."


class AiSummaryResultNotFoundError(NotFoundError):
    """재생성할 검진 결과가 없음. 검진 결과 상세와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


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


class AiEvaluationRegenerateNotAllowedError(ConflictError):
    """검토 확정·발송 중·모두 발송이면 유소견을 다시 판정하지 않는다 (2026-12-18 결정)."""

    code = "AI_EVALUATION_REGENERATE_NOT_ALLOWED"
    message = "지금은 유소견을 다시 판정할 수 없습니다."


class AiEvaluationRequestFailedError(BadGatewayError):
    """AI 서버에 재판정 요청을 보내지 못함. 상태는 바꾸지 않는다 (2026-12-18 결정)."""

    code = "AI_EVALUATION_REQUEST_FAILED"
    message = "AI 서버에 요청하지 못했습니다. 잠시 뒤 다시 시도해 주세요."
