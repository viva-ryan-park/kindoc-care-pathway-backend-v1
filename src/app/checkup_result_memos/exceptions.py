from app.core.exceptions import ForbiddenError, NotFoundError


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class MemoNotFoundError(NotFoundError):
    """이 검진 결과에 그 메모가 없다."""

    code = "MEMO_NOT_FOUND"
    message = "메모를 찾을 수 없습니다."


class MemoDeleteDeniedError(ForbiddenError):
    """자기가 쓴 메모만 지운다 (2026-12-21 결정, 웹 화면과 같음. 기존 서버는 같은 구분이면 지움)."""

    code = "MEMO_DELETE_DENIED"
    message = "직접 쓴 메모만 지울 수 있습니다."
