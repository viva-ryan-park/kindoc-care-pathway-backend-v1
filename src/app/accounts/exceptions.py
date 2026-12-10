from app.core.exceptions import BusinessRuleError, ConflictError, NotFoundError


class AccountEmailDuplicatedError(ConflictError):
    code = "ACCOUNT_EMAIL_DUPLICATED"
    message = "이미 사용 중인 아이디입니다."


class AccountCenterInvalidError(BusinessRuleError):
    code = "ACCOUNT_CENTER_INVALID"
    message = "병원 담당자는 소속 센터가 필요하고, 관리자는 소속 센터를 넣지 않습니다."


class PasswordPolicyViolationError(BusinessRuleError):
    code = "PASSWORD_POLICY_VIOLATION"
    message = "비밀번호는 영문, 숫자, 특수문자를 모두 넣어 8~64자로 정해 주세요."


class PasswordReusedError(BusinessRuleError):
    """최근에 쓴 비밀번호다 (PW-03). 지금 비밀번호도 포함한다."""

    code = "PASSWORD_REUSED"
    message = "최근에 사용한 비밀번호는 다시 쓸 수 없습니다. 다른 비밀번호를 정해 주세요."


class AccountNotFoundError(NotFoundError):
    code = "ACCOUNT_NOT_FOUND"
    message = "계정을 찾을 수 없습니다."
