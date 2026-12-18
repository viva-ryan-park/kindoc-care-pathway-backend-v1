from app.core.exceptions import BadRequestError


class BulkUploadFileTypeError(BadRequestError):
    """xlsx 가 아니거나 열 수 없는 파일 (기존 4000098)."""

    code = "BULK_UPLOAD_FILE_TYPE_INVALID"
    message = "xlsx 파일만 올릴 수 있습니다."


class BulkUploadTemplateError(BadRequestError):
    """양식 시트가 없다 (기존 4000099). 3행 기본 칸 제목이 제자리에 없거나 (details 에 columns)
    3행 검사 코드가 DB 에 없다 (details 에 smallCheckupCodes, 2026-12-18 결정)."""

    code = "BULK_UPLOAD_TEMPLATE_INVALID"
    message = "일괄 등록 양식이 아닙니다. 양식을 내려받아 작성해 주세요."


class BulkUploadFileTooLargeError(BadRequestError):
    """details 에 받을 수 있는 크기(바이트)를 담는다."""

    code = "BULK_UPLOAD_FILE_TOO_LARGE"
    message = "파일이 너무 큽니다."


class BulkUploadTooManyRowsError(BadRequestError):
    """details 에 받을 수 있는 데이터 줄 수를 담는다."""

    code = "BULK_UPLOAD_TOO_MANY_ROWS"
    message = "한 번에 올릴 수 있는 줄 수를 넘었습니다."
