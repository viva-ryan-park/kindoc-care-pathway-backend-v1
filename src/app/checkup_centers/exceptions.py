from app.core.exceptions import BusinessRuleError, ConflictError, NotFoundError


class CheckupCenterNotFoundError(NotFoundError):
    code = "CENTER_NOT_FOUND"
    message = "센터를 찾을 수 없습니다."


class CenterCodeNotFoundError(NotFoundError):
    """입력한 병원코드의 센터가 없음. 계정 만들기·고치기에서 코드를 입력받을 때 쓴다."""

    code = "CENTER_CODE_NOT_FOUND"
    message = "입력하신 검진센터 코드가 존재하지 않습니다. 올바른 검진센터 코드를 입력해주세요."


class HospitalCategoryNotFoundError(NotFoundError):
    code = "HOSPITAL_CATEGORY_NOT_FOUND"
    message = "병원카테고리를 찾을 수 없습니다."


class CenterCodeDuplicatedError(ConflictError):
    code = "CENTER_CODE_DUPLICATED"
    message = "이미 사용 중인 병원코드입니다."


class CenterInUseError(ConflictError):
    code = "CENTER_IN_USE"
    message = (
        "계정이나 검진 결과가 있는 센터는 삭제할 수 없습니다. "
        "삭제 대신 운영 여부를 운영 안 함으로 바꿔 주세요."
    )


class CenterNotOperatingError(BusinessRuleError):
    code = "CENTER_NOT_OPERATING"
    message = "운영하지 않는 센터입니다."
