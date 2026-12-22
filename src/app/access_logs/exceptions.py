from app.core.exceptions import ForbiddenError, NotFoundError


class AccessReasonRequiredError(ForbiddenError):
    """관리자가 열람 사유를 등록하지 않고 수검자 상세를 열려 했다 (보안 기준서 4절).

    화면은 사유 창을 띄우고, 사유를 등록한 뒤 상세를 다시 부른다.
    """

    code = "ACCESS_REASON_REQUIRED"
    message = "열람 사유를 먼저 입력해 주세요."


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."
