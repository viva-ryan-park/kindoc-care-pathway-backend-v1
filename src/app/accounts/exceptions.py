from app.core.exceptions import BusinessRuleError, ConflictError, NotFoundError


class AccountEmailDuplicatedError(ConflictError):
    code = "ACCOUNT_EMAIL_DUPLICATED"
    message = "중복된 이메일입니다. 다른 이메일을 사용해주세요."


class AccountNotFoundError(NotFoundError):
    code = "ACCOUNT_NOT_FOUND"
    message = "계정을 찾을 수 없습니다."


class OwnAccountChangeNotAllowedError(BusinessRuleError):
    """내 계정의 롤·계정 관리 권한·사용 여부를 바꾸려 했다.

    스스로 권한을 잃거나 넓히지 못하게 막는다.
    """

    code = "OWN_ACCOUNT_CHANGE_NOT_ALLOWED"
    message = "내 계정의 롤, 계정 관리 권한, 사용 여부는 바꿀 수 없습니다."
