from app.core.exceptions import (
    BadGatewayError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class EvaluationNotConfirmableError(ConflictError):
    """분류 성공·검토 확정·발송 중·모두 발송에서만 확정한다 (기존과 같음, 기존은 400).

    details 에 지금 유소견 상태를 담는다.
    """

    code = "EVALUATION_NOT_CONFIRMABLE"
    message = "분류 성공 이후의 유소견만 검토 확정할 수 있습니다."


class EvaluationItemNotFoundError(BadRequestError):
    """판정 항목에 없는 소분류 코드다 (기존과 같음). details 에 그 코드를 담는다."""

    code = "EVALUATION_ITEM_NOT_FOUND"
    message = "판정 항목에 없는 검사항목 코드입니다."


class EvaluationNotFoundError(NotFoundError):
    """이 검진 결과에 AI 가 판정한 그 번호가 없다 (기존과 같음, 기존은 400).

    재분류로 갈린 옛 판정 번호도 여기서 막는다. 오래된 화면의 요청이 다른 항목에 붙지 않게 한다.
    """

    code = "EVALUATION_NOT_FOUND"
    message = "유소견 판정을 찾을 수 없습니다."


class EvaluationNotSchedulableError(ConflictError):
    """검토 확정·발송 중·모두 발송에서만 발송일을 정한다 (기존과 같음, 기존은 400).

    details 에 지금 유소견 상태를 담는다.
    """

    code = "EVALUATION_NOT_SCHEDULABLE"
    message = "검토 확정한 유소견만 발송일을 지정할 수 있습니다."


class EvaluationSendNotReservedError(ConflictError):
    """예약 중인 발송만 취소한다. 성공·실패로 끝난 줄은 취소하지 않는다 (기존과 같음, 기존 400)."""

    code = "EVALUATION_SEND_NOT_RESERVED"
    message = "취소할 발송 예약이 없습니다."


class EvaluationSendDateError(BadRequestError):
    """가장 이른 발송일보다 앞선 날이다 (기존과 같음). details 에 가장 이른 날을 담는다."""

    code = "EVALUATION_SEND_DATE_INVALID"
    message = "고를 수 없는 발송일입니다."


class EvaluationSendAlreadyProcessingError(ConflictError):
    """메시지허브가 이미 가져간 발송이라 바꾸거나 취소할 수 없다 (2026-12-21 결정).

    details 에 판정 번호를 담는다.
    """

    code = "EVALUATION_SEND_ALREADY_PROCESSING"
    message = "이미 발송 처리 중이라 바꾸거나 취소할 수 없습니다."


class EvaluationSendMsgHubFailedError(BadGatewayError):
    """메시지허브에 넣거나 지우지 못했다. 알림톡 템플릿이 없을 때도 같다 (2026-12-21 결정).

    예약은 바뀌지 않는다.
    """

    code = "EVALUATION_SEND_MSGHUB_FAILED"
    message = "알림톡 발송 등록에 실패했습니다. 잠시 뒤 다시 시도해 주세요."
