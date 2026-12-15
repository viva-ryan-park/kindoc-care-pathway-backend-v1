from app.core.exceptions import ConflictError, NotFoundError


class CheckupCenterNotFoundError(NotFoundError):
    code = "CENTER_NOT_FOUND"
    message = "센터를 찾을 수 없습니다."


class HospitalCategoryNotFoundError(NotFoundError):
    code = "HOSPITAL_CATEGORY_NOT_FOUND"
    message = "병원카테고리를 찾을 수 없습니다."


class CenterCodeDuplicatedError(ConflictError):
    code = "CENTER_CODE_DUPLICATED"
    message = "이미 사용 중인 병원코드입니다."


class CenterInUseError(ConflictError):
    code = "CENTER_IN_USE"
    message = "사용 중인 센터는 삭제할 수 없습니다. 사용 여부를 꺼 주세요."
