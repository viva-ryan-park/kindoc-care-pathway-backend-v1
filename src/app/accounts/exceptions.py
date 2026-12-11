from app.core.exceptions import ConflictError


class AccountEmailDuplicatedError(ConflictError):
    code = "ACCOUNT_EMAIL_DUPLICATED"
    message = "중복된 이메일입니다. 다른 이메일을 사용해주세요."
