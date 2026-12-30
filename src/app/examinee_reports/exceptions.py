from app.core.exceptions import (
    BadGatewayError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)


class ExamineeReportNotFoundError(NotFoundError):
    """없는 링크, 유소견 알림톡을 보낸 적 없음, 볼 수 있는 기간이 지남.

    어느 것인지 알려 주지 않는다.
    """

    code = "EXAMINEE_REPORT_NOT_FOUND"
    message = "볼 수 있는 보고서가 없습니다."


class IdentityVerificationRequiredError(UnauthorizedError):
    """본인인증을 하지 않았거나, 시간이 지났거나, 다른 보고서에서 본인인증했다."""

    code = "IDENTITY_VERIFICATION_REQUIRED"
    message = "본인인증이 필요합니다."


class ExamineeIdentityMismatchError(ForbiddenError):
    """본인인증한 사람이 수검자와 다르다. 어떤 값이 다른지 알려 주지 않는다."""

    code = "EXAMINEE_IDENTITY_MISMATCH"
    message = "본인인증 정보가 검진 정보와 일치하지 않습니다."


class IdentityVerificationFailedError(BadGatewayError):
    """포트원에서 본인인증 결과를 받지 못했다. 다시 인증하면 될 수 있다."""

    code = "IDENTITY_VERIFICATION_FAILED"
    message = "본인인증 결과를 확인하지 못했습니다. 다시 시도해 주세요."
