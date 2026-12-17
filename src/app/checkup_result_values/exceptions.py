from app.core.exceptions import BusinessRuleError


class CheckupCodeUnknownError(BusinessRuleError):
    """details 에 없는 소분류 코드들을 담는다."""

    code = "CHECKUP_CODE_UNKNOWN"
    message = "없는 검사 코드가 있습니다."


class CheckupResultNotAllowedError(BusinessRuleError):
    """details 에 결과 입력 대상이 아니거나 사용 중지인 소분류 코드들을 담는다."""

    code = "CHECKUP_RESULT_NOT_ALLOWED"
    message = "결과 값을 입력받지 않는 검사 항목이 있습니다."


class CheckupResultValueInvalidError(BusinessRuleError):
    """details 에 값 형식이 틀린 소분류 코드와 허용 형식을 담는다."""

    code = "CHECKUP_RESULT_VALUE_INVALID"
    message = "결과 값 형식이 맞지 않는 검사 항목이 있습니다."
