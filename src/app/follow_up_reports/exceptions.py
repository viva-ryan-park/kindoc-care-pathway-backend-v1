from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다. 여러 건이면 details 에 없는 번호를 담는다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다. 여러 건이면 details 에 범위 밖 번호를 담는다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class FollowUpSendNotAvailableError(ConflictError):
    """종합소견 확정 전에는 추적관찰 보고서를 발송 예약하지 않는다 (2026-12-18 결정, 기존과 다름).

    details 에 확정 전인 검진 결과 번호를 담는다.
    """

    code = "FOLLOW_UP_SEND_NOT_AVAILABLE"
    message = "종합소견을 확정한 검진 결과만 발송 예약할 수 있습니다."


class FollowUpSendNotReservedError(ConflictError):
    """발송예약인 건만 발송 예약 취소한다 (2026-12-18 결정, 기존은 서버가 보지 않음)."""

    code = "FOLLOW_UP_SEND_NOT_RESERVED"
    message = "발송예약인 검진 결과만 발송 예약을 취소할 수 있습니다."
