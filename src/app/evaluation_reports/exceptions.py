from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class EvaluationReportNotAvailableError(ConflictError):
    """소견확정·발송관리중·발송완료에서만 보고서를 본다.

    details 에 지금 유소견 상태를 담는다.
    """

    code = "EVALUATION_REPORT_NOT_AVAILABLE"
    message = "소견확정한 뒤에 유소견 보고서를 볼 수 있습니다."
