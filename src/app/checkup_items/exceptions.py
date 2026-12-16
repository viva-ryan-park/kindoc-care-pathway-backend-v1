from app.core.exceptions import BusinessRuleError, ConflictError, NotFoundError


class LargeCheckupNotFoundError(NotFoundError):
    code = "LARGE_CHECKUP_NOT_FOUND"
    message = "대분류를 찾을 수 없습니다."


class LargeCheckupCodeDuplicatedError(ConflictError):
    code = "LARGE_CHECKUP_CODE_DUPLICATED"
    message = "이미 사용 중인 대분류 코드입니다."


class MiddleCheckupNotFoundError(NotFoundError):
    code = "MIDDLE_CHECKUP_NOT_FOUND"
    message = "중분류를 찾을 수 없습니다."


class MiddleCheckupCodeDuplicatedError(ConflictError):
    code = "MIDDLE_CHECKUP_CODE_DUPLICATED"
    message = "이미 사용 중인 중분류 코드입니다."


class SmallCheckupNotFoundError(NotFoundError):
    code = "SMALL_CHECKUP_NOT_FOUND"
    message = "검사 항목을 찾을 수 없습니다."


class SmallCheckupCodeDuplicatedError(ConflictError):
    code = "SMALL_CHECKUP_CODE_DUPLICATED"
    message = "이미 사용 중인 검사 코드입니다."


class SmallCheckupEvaluationLockedError(BusinessRuleError):
    """판정 항목은 상위 분류 말고는 화면에서 바꿀 수 없다 (2026-12-16 결정)."""

    code = "SMALL_CHECKUP_EVALUATION_LOCKED"
    message = "판정에 쓰는 검사 항목은 분류만 바꿀 수 있습니다."
