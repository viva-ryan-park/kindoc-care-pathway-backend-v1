from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다. 화면은 코드 하나로 처리한다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class SummaryConfirmSentError(ConflictError):
    """발송 상태가 있으면 종합소견을 확정하지 않는다. 검진 결과 수정 막기와 같은 코드다.

    기존은 발송 상태와 상관없이 확정했다 (2026-12-17 결정, 기존과 다름).
    """

    code = "CHECKUP_RESULT_LOCKED"
    message = "발송 상태가 있는 검진 결과는 종합소견을 확정할 수 없습니다."


class SummaryNotConfirmedError(ConflictError):
    """종합소견 확정 상태일 때만 종합소견 확정을 취소한다 (2026-12-18 결정, 새 기능)."""

    code = "SUMMARY_NOT_CONFIRMED"
    message = "종합소견을 확정한 검진 결과만 확정을 취소할 수 있습니다."
