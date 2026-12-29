from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.enums.checkup_results import (
    EvaluationGuideRejectReason,
    EvaluationReviewBlockReason,
    EvaluationScheduleRejectReason,
)


class CheckupResultNotFoundError(NotFoundError):
    """상세(checkup_result_details)와 같은 코드다."""

    code = "CHECKUP_RESULT_NOT_FOUND"
    message = "검진 결과를 찾을 수 없습니다."


class CheckupResultAccessDeniedError(ForbiddenError):
    """등록·상세의 범위 밖 오류와 같은 코드다."""

    code = "CENTER_ACCESS_DENIED"
    message = "이 센터의 데이터를 다룰 권한이 없습니다."


class EvaluationNotConfirmableError(ConflictError):
    """분류가 끝난 유소견만 확정한다. AI 가 모든 검사를 판정하지 못한 분류실패도 받는다.

    details 에 지금 유소견 상태를 담는다.
    """

    code = "EVALUATION_NOT_CONFIRMABLE"
    message = "분류가 끝난 유소견만 확정할 수 있습니다."


_REVIEW_BLOCK_MESSAGES = {
    EvaluationReviewBlockReason.STATE_NOT_READY: (
        "검사 상태가 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요."
    ),
    EvaluationReviewBlockReason.LEVEL_CHANGED: (
        "다른 사람이 먼저 판정을 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationReviewBlockReason.ALREADY_REVIEWED: "이미 검토를 마친 검사입니다.",
    EvaluationReviewBlockReason.LEVEL_EXISTS: ("판정이 있는 검사는 확인불가로 처리할 수 없습니다."),
    EvaluationReviewBlockReason.SEND_RESULT_PENDING: (
        "발송 결과를 확인하는 중이라 판정을 바꿀 수 없습니다."
    ),
    EvaluationReviewBlockReason.SCHEDULE_CHANGED: (
        "다른 사람이 먼저 예약을 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationReviewBlockReason.GUIDE_TEXT_CHANGED: (
        "안내 문구가 바뀌었습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationReviewBlockReason.STANDARD_MISSING: (
        "안내 문구나 추적 주기 기준이 없습니다. 관리자에게 문의해 주세요."
    ),
}


class EvaluationReviewRejectedError(ConflictError):
    """확정하거나 판정을 바꿀 수 없는 검사가 있다. 보낸 순서로 첫 검사를 알린다.

    메시지에 검사 이름과 까닭을, details 에 판정 번호와 까닭 코드를 담는다.
    """

    code = "EVALUATION_REVIEW_REJECTED"
    message = "확정할 수 없는 검사가 있습니다."

    def __init__(
        self, evaluation_id: int, small_checkup_name: str, reason: EvaluationReviewBlockReason
    ) -> None:
        super().__init__(
            f"{small_checkup_name}: {_REVIEW_BLOCK_MESSAGES[reason]}",
            details=[{"evaluationId": evaluation_id, "reason": reason}],
        )


class EvaluationNotFoundError(NotFoundError):
    """이 검진 결과에 AI 가 판정한 그 번호가 없다.

    재분류로 갈린 옛 판정 번호도 여기서 막는다. 오래된 화면의 요청이 다른 항목에 붙지 않게 한다.
    """

    code = "EVALUATION_NOT_FOUND"
    message = "유소견 판정을 찾을 수 없습니다."


class EvaluationNotSchedulableError(ConflictError):
    """분류가 끝난 유소견만 발송일을 정하거나 예약을 취소한다.

    details 에 지금 유소견 상태를 담는다.
    """

    code = "EVALUATION_NOT_SCHEDULABLE"
    message = "분류가 끝난 유소견만 발송일을 지정할 수 있습니다."


class EvaluationSendNotReservedError(ConflictError):
    """예약 중인 발송만 취소한다. 성공·실패로 끝난 줄은 취소하지 않는다."""

    code = "EVALUATION_SEND_NOT_RESERVED"
    message = "취소할 발송 예약이 없습니다."


class EvaluationSendScheduleChangedError(ConflictError):
    """취소하려는 예약이 화면이 본 예약과 다르다. details 에 판정 번호를 담는다."""

    code = "EVALUATION_SEND_SCHEDULE_CHANGED"
    message = "다른 사람이 먼저 예약을 바꿨습니다. 새로고침 후 다시 시도해 주세요."


_SCHEDULE_REJECT_MESSAGES = {
    EvaluationScheduleRejectReason.STATE_NOT_READY: (
        "검사 상태가 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요."
    ),
    EvaluationScheduleRejectReason.NOT_REVIEWED: (
        "검토를 마친 검사만 발송일을 지정할 수 있습니다."
    ),
    EvaluationScheduleRejectReason.SEND_STATUS_CHANGED: (
        "다른 사람이 먼저 발송 상태를 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationScheduleRejectReason.ALREADY_SENT: (
        "판정이 그대로인 발송완료 검사는 다시 보낼 수 없습니다."
    ),
    EvaluationScheduleRejectReason.LEVEL_CHANGED: (
        "다른 사람이 먼저 판정을 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationScheduleRejectReason.SCHEDULE_CHANGED: (
        "다른 사람이 먼저 예약을 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationScheduleRejectReason.FOLLOWUP_CHANGED: (
        "추적 설정이 바뀌었습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationScheduleRejectReason.STANDARD_MISSING: (
        "추적 주기 기준이 없습니다. 관리자에게 문의해 주세요."
    ),
    EvaluationScheduleRejectReason.CYCLE_NOT_ALLOWED: (
        "즉시와 1개월은 기준 주기일 때만 선택할 수 있습니다."
    ),
    EvaluationScheduleRejectReason.SEND_DATE_MISMATCH: (
        "선택한 주기의 발송일과 다릅니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationScheduleRejectReason.SEND_RESULT_PENDING: (
        "발송 결과를 확인하는 중이라 예약할 수 없습니다."
    ),
}


class EvaluationScheduleRejectedError(ConflictError):
    """발송일을 지정할 수 없는 검사가 있다. 보낸 순서로 첫 검사를 알린다.

    메시지에 검사 이름과 까닭을, details 에 판정 번호와 까닭 코드를 담는다.
    """

    code = "EVALUATION_SCHEDULE_REJECTED"
    message = "발송일을 지정할 수 없는 검사가 있습니다."

    def __init__(
        self, evaluation_id: int, small_checkup_name: str, reason: EvaluationScheduleRejectReason
    ) -> None:
        super().__init__(
            f"{small_checkup_name}: {_SCHEDULE_REJECT_MESSAGES[reason]}",
            details=[{"evaluationId": evaluation_id, "reason": reason}],
        )


class EvaluationSendDateError(BadRequestError):
    """가장 이른 발송일보다 앞선 날이다. details 에 판정 번호와 가장 이른 날을 담는다."""

    code = "EVALUATION_SEND_DATE_INVALID"
    message = "고를 수 없는 발송일입니다."


class EvaluationSendAlreadyProcessingError(ConflictError):
    """메시지허브에 넣으려고 집었거나 넣은 발송이라 취소할 수 없다.

    details 에 판정 번호를 담는다.
    """

    code = "EVALUATION_SEND_ALREADY_PROCESSING"
    message = "이미 발송 처리 중이라 취소할 수 없습니다."


class EvaluationStateNotReadyError(ConflictError):
    """검사별 상태가 만들어지지 않은 검사다. details 에 판정 번호를 담는다."""

    code = "EVALUATION_STATE_NOT_READY"
    message = "검사 상태가 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요."


_GUIDE_REJECT_MESSAGES = {
    EvaluationGuideRejectReason.LEVEL_CHANGED: (
        "다른 사람이 먼저 판정을 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationGuideRejectReason.NOT_REVIEWED: (
        "분류와 검토를 마친 검사만 안내를 수정할 수 있습니다."
    ),
    EvaluationGuideRejectReason.GUIDE_NOT_READY: (
        "안내가 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요."
    ),
    EvaluationGuideRejectReason.GUIDE_CHANGED: (
        "다른 사람이 먼저 안내를 수정했습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationGuideRejectReason.CENTER_DEFAULT_CHANGED: (
        "다른 사람이 먼저 병원 기본 문구를 바꿨습니다. 새로고침 후 다시 시도해 주세요."
    ),
    EvaluationGuideRejectReason.STANDARD_MISSING: (
        "안내 문구 기준이 없습니다. 관리자에게 문의해 주세요."
    ),
}


class EvaluationGuideRejectedError(ConflictError):
    """안내를 고칠 수 없다. details 에 판정 번호와 까닭 코드를 담는다."""

    code = "EVALUATION_GUIDE_REJECTED"
    message = "안내를 수정할 수 없습니다."

    def __init__(self, evaluation_id: int, reason: EvaluationGuideRejectReason) -> None:
        super().__init__(
            _GUIDE_REJECT_MESSAGES[reason],
            details=[{"evaluationId": evaluation_id, "reason": reason}],
        )
