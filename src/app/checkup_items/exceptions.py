from app.core.exceptions import ConflictError, NotFoundError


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
