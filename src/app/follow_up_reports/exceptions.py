from app.core.exceptions import ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다. 화면은 코드 하나로 처리한다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."
