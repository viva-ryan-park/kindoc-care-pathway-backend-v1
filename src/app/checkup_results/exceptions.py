from app.core.exceptions import BusinessRuleError, ConflictError, ForbiddenError, NotFoundError


class ThirdPartyConsentRequiredError(BusinessRuleError):
    """등록 화면은 정보제공동의가 '동의'일 때만 보낸다. API 를 바로 불러도 같게 막는다."""

    code = "THIRD_PARTY_CONSENT_REQUIRED"
    message = "정보제공동의가 필요합니다."


class CheckupResultValueEmptyError(BusinessRuleError):
    """details 에 빈 값을 보낸 소분류 코드들을 담는다."""

    code = "CHECKUP_RESULT_VALUE_EMPTY"
    message = "결과 값이 비어 있는 검사 항목이 있습니다."


class CenterAccessDeniedError(ForbiddenError):
    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class CheckupResultDuplicatedError(ConflictError):
    """details 에 이미 있는 검진 결과 번호를 담는다. 화면은 그 상세로 보낸다."""

    code = "CHECKUP_RESULT_DUPLICATED"
    message = "이미 등록된 검진 결과가 있습니다. 상세 화면에서 수정해 주세요."


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultNotEditableError(BusinessRuleError):
    """현장 결과만 고친다. 착한의사 결과는 이관 여부가 정해지면 다시 본다."""

    code = "CHECKUP_RESULT_NOT_EDITABLE"
    message = "현장에서 등록한 검진 결과만 수정할 수 있습니다."
