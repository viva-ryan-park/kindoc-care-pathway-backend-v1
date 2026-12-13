from app.core.exceptions import ConflictError, NotFoundError


class AccountEmailDuplicatedError(ConflictError):
    code = "ACCOUNT_EMAIL_DUPLICATED"
    message = "중복된 이메일입니다. 다른 이메일을 사용해주세요."


class AccountNotFoundError(NotFoundError):
    code = "ACCOUNT_NOT_FOUND"
    message = "계정을 찾을 수 없습니다."
