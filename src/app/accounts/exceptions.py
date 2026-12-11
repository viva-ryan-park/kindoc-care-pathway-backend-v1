from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError


class AccountEmailDuplicatedError(ConflictError):
    code = "ACCOUNT_EMAIL_DUPLICATED"
    message = "중복된 이메일입니다. 다른 이메일을 사용해주세요."


class LoginFailedError(UnauthorizedError):
    """없는 이메일과 틀린 비밀번호를 같은 오류로 알린다. 계정이 있는지 드러나지 않게 한다."""

    code = "LOGIN_FAILED"
    message = "가입되지 않은 아이디이거나, 잘못된 비밀번호입니다."


class AccountStoppedError(ForbiddenError):
    """비밀번호가 맞을 때만 알린다. 틀린 비밀번호로 계정 상태를 알 수 없게 한다."""

    code = "ACCOUNT_STOPPED"
    message = "사용이 중지된 계정입니다. 관리자에게 문의해 주세요."


class AccountNotFoundError(NotFoundError):
    code = "ACCOUNT_NOT_FOUND"
    message = "계정을 찾을 수 없습니다."
