from app.core.exceptions import BusinessRuleError, ConflictError, ForbiddenError


class ThirdPartyConsentRequiredError(BusinessRuleError):
    """등록 화면은 정보제공동의가 '동의'일 때만 보낸다. API 를 바로 불러도 같게 막는다."""

    code = "THIRD_PARTY_CONSENT_REQUIRED"
    message = "정보제공동의가 필요합니다."


class CheckupResultValueEmptyError(BusinessRuleError):
    """details 에 빈 값을 보낸 소분류 코드들을 담는다."""

    code = "CHECKUP_RESULT_VALUE_EMPTY"
    message = "결과 값이 비어 있는 검사 항목이 있습니다."


class CheckupCodeUnknownError(BusinessRuleError):
    """details 에 없는 소분류 코드들을 담는다."""

    code = "CHECKUP_CODE_UNKNOWN"
    message = "없는 검사 코드가 있습니다."


class CheckupResultNotAllowedError(BusinessRuleError):
    """details 에 결과 입력 대상이 아닌 소분류 코드들을 담는다."""

    code = "CHECKUP_RESULT_NOT_ALLOWED"
    message = "결과 값을 입력받지 않는 검사 항목이 있습니다."


class CheckupResultValueInvalidError(BusinessRuleError):
    """details 에 값 형식이 틀린 소분류 코드와 허용 형식을 담는다."""

    code = "CHECKUP_RESULT_VALUE_INVALID"
    message = "결과 값 형식이 맞지 않는 검사 항목이 있습니다."


class CenterAccessDeniedError(ForbiddenError):
    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class CheckupResultDuplicatedError(ConflictError):
    """details 에 이미 있는 검진 결과 번호를 담는다. 화면은 그 상세로 보낸다."""

    code = "CHECKUP_RESULT_DUPLICATED"
    message = "이미 등록된 검진 결과가 있습니다. 상세 화면에서 수정해 주세요."


class CheckupResultLockedError(ConflictError):
    """일괄 등록이 덮어쓰려는 결과가 소견확정이거나 발송 상태가 있다 (2026-12-17 결정)."""

    code = "CHECKUP_RESULT_LOCKED"
    message = (
        "소견을 확정했거나 발송한 검진 결과는 덮어쓸 수 없습니다. 상세 화면에서 수정해 주세요."
    )
