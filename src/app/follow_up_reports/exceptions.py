from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다. 여러 건이면 details 에 없는 번호를 담는다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다. 여러 건이면 details 에 범위 밖 번호를 담는다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class FollowUpSendNotReservedError(ConflictError):
    """발송예약이거나 다시 시도할 발송실패인 건만 발송 예약 취소한다."""

    code = "FOLLOW_UP_SEND_NOT_RESERVED"
    message = "발송예약이거나 다시 시도할 검진 결과만 발송 예약을 취소할 수 있습니다."


class FollowUpSendAlreadyProcessingError(ConflictError):
    """메시지허브에 넣으려고 집었거나 넣은 발송이라 바꾸거나 취소할 수 없다.

    details 에 검진 결과 번호를 담는다.
    """

    code = "FOLLOW_UP_SEND_ALREADY_PROCESSING"
    message = "이미 발송 처리 중인 추적관찰 보고서입니다."
