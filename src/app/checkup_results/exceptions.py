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


class CheckupResultLockedError(ConflictError):
    """일괄 등록이 덮어쓰려는 결과가 소견확정이거나 발송 상태가 있다 (2026-12-17 결정)."""

    code = "CHECKUP_RESULT_LOCKED"
    message = (
        "소견을 확정했거나 발송한 검진 결과는 덮어쓸 수 없습니다. 상세 화면에서 수정해 주세요."
    )


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultNotEditableError(BusinessRuleError):
    """현장 결과만 고친다. 착한의사 결과는 이관 여부가 정해지면 다시 본다 (2026-12-17 결정)."""

    code = "CHECKUP_RESULT_NOT_EDITABLE"
    message = "현장에서 등록한 검진 결과만 수정할 수 있습니다."


class CheckupResultConfirmedError(ConflictError):
    """소견을 확정한 결과는 확정을 취소한 뒤 고친다. 일괄 등록의 덮어쓰기 막기와 같은 코드다.

    기존은 확정도 고칠 수 있었다 (2026-12-17 결정, 기존과 다름).
    """

    code = "CHECKUP_RESULT_LOCKED"
    message = "소견을 확정한 검진 결과는 확정을 취소한 뒤 수정할 수 있습니다."


class CheckupResultSentError(ConflictError):
    """발송 상태가 있는 결과는 고치지 않는다. 일괄 등록의 덮어쓰기 막기와 같은 코드다.

    발송을 만들 때 다시 본다 (2026-12-17 결정).
    """

    code = "CHECKUP_RESULT_LOCKED"
    message = "발송한 검진 결과는 수정할 수 없습니다."
