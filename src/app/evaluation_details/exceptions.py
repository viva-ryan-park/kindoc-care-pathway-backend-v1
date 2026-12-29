from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class EvaluationNotFoundError(NotFoundError):
    """검사별 확정·발송 예약(evaluations)과 같은 코드다. details 에 판정 번호를 담는다."""

    code = "EVALUATION_NOT_FOUND"
    message = "유소견 판정을 찾을 수 없습니다."


class EvaluationNotReviewedError(ConflictError):
    """검토를 마친 검사만 알림톡을 미리 본다. details 에 판정 번호를 담는다."""

    code = "EVALUATION_NOT_REVIEWED"
    message = "분류와 검토를 마친 검사만 미리 볼 수 있습니다."
