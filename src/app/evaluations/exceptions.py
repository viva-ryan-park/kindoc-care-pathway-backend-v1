from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError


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
