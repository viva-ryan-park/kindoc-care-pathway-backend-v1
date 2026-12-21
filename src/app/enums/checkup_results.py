from enum import StrEnum


class CheckupType(StrEnum):
    """검진 타입. 기존은 숫자(1~6)였으나 규칙대로 이름을 저장한다."""

    # 종합 (기존 1)
    TOTAL = "TOTAL"
    # 국가 (기존 2)
    NATIONAL = "NATIONAL"
    # 채용 (기존 3)
    RECRUIT = "RECRUIT"
    # 특수 (기존 4)
    SPECIAL = "SPECIAL"
    # 추가 (기존 5)
    ADDITIONAL = "ADDITIONAL"
    # 안과 (기존 6)
    OPHTHALMOLOGY = "OPHTHALMOLOGY"


class ReservationType(StrEnum):
    """예약 방식. 기존은 한글 값(착한의사, 현장, 기업)이었다."""

    # 착한의사
    ADOC = "ADOC"
    # 현장
    WALK_IN = "WALK_IN"
    # 기업
    PLATFORM = "PLATFORM"


class SummaryState(StrEnum):
    """종합소견 상태. 기존 state 한 칸에 섞여 있던 소견 쪽 값만 담는다 (이름은 기존과 같음)."""

    # 등록완료
    REGISTERED = "REGISTERED"
    # 소견생성중
    AI_SUMMARY_PROCESSING = "AI_SUMMARY_PROCESSING"
    # 소견생성
    AI_SUMMARY_SUCCESS = "AI_SUMMARY_SUCCESS"
    # 생성실패
    AI_SUMMARY_FAIL = "AI_SUMMARY_FAIL"
    # 소견확정
    SUMMARY_CONFIRM = "SUMMARY_CONFIRM"


class SendState(StrEnum):
    """발송 상태. 기존 state 한 칸에 섞여 있던 발송 쪽 값만 담는다. 발송예약 전에는 값이 없다."""

    # 발송예약
    WAIT = "WAIT"
    # 발송성공
    SUCCESS = "SUCCESS"
    # 발송실패
    FAIL = "FAIL"
    # 발송취소
    CANCEL = "CANCEL"


class EvaluationState(StrEnum):
    """유소견 상태 (기존 7개 값과 같은 순서)."""

    # 결과등록
    REGISTERED = "REGISTERED"
    # 분류중
    AI_PROCESSING = "AI_PROCESSING"
    # 분류 성공
    AI_SUCCESS = "AI_SUCCESS"
    # 분류실패
    AI_FAILURE = "AI_FAILURE"
    # 검토 확정
    AI_CONFIRM = "AI_CONFIRM"
    # 발송 중
    SENDING = "SENDING"
    # 모두 발송
    ALL_SENT = "ALL_SENT"


# 유소견 확정 뒤 구간. 시스템(AI 요청·콜백)은 이 상태를 덮지 않는다 (기존과 같은 세 값).
CONFIRMED_EVALUATION_STATES = frozenset(
    {EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT}
)


class SummaryKind(StrEnum):
    """종합소견 한 줄이 어떤 소견인지. 기존 값은 하이픈(AI-PRIMARY)이었다."""

    # AI 가 처음 만든 소견
    AI_PRIMARY = "AI_PRIMARY"
    # AI 가 다시 만든 소견
    AI_SECONDARY = "AI_SECONDARY"
    # 병원 소견 (개별 등록·수정의 hospitalSummary, 엑셀의 병원 소견 칸)
    HUMAN_PRIMARY = "HUMAN_PRIMARY"
    # 사용자가 확정한 소견
    HUMAN_CONFIRMED = "HUMAN_CONFIRMED"


class DispatchStateType(StrEnum):
    """상태 이력 한 줄이 어느 상태를 바꾼 것인지 (기존에 없는 값)."""

    # 종합소견 상태 (SummaryState)
    SUMMARY = "SUMMARY"
    # 발송 상태 (SendState)
    SEND = "SEND"
    # 유소견 상태 (EvaluationState). 기존은 따로 둔 테이블이었다 (2026-12-18 결정으로 합침)
    EVALUATION = "EVALUATION"


class EvaluationLevel(StrEnum):
    """유소견 판정 등급. 기존은 숫자(1~3)였고 AI 서버와는 숫자로 주고받는다 (2026-12-18 결정)."""

    # 낮음 (기존 1)
    LOW = "LOW"
    # 중간 (기존 2)
    MEDIUM = "MEDIUM"
    # 높음 (기존 3)
    HIGH = "HIGH"


class EvaluationSendStatus(StrEnum):
    """유소견 안내 발송 예약 한 줄의 상태. 기존은 숫자(1~4)였다 (2026-12-21 결정).

    예약 한 줄은 RESERVED 에서 나머지 하나로 한 번만 바뀐다. 날짜를 바꾸면 줄을 CANCEL 로 닫고
    새 줄을 만든다 (기존과 같음).
    """

    # 예약 (기존 1)
    RESERVED = "RESERVED"
    # 발송 성공 (기존 2)
    SUCCESS = "SUCCESS"
    # 발송 실패 (기존 3)
    FAIL = "FAIL"
    # 취소 (기존 4)
    CANCEL = "CANCEL"


class CheckupResultDateType(StrEnum):
    """종합소견 목록 기간의 기준 (기존 이름과 같음)."""

    # 등록일기준: 등록(수정)일시 = 소견 수정 시각, 없으면 처음 만든 시각 (2026-12-17 결정)
    CREATED = "CREATED"
    # 검진완료일기준: 검진일
    DONE_AT = "DONE_AT"


class FollowUpSendState(StrEnum):
    """추적관찰 목록의 발송 상태. 발송 상태가 없는 건을 소견확정 여부로 나눈다 (2026-12-18 결정).

    기존은 발송 상태가 없으면 소견 상태와 관계없이 모두 발송가능이었다.
    """

    # 발송불가: 소견 확정 전이고 발송 상태가 없음
    UNAVAILABLE = "UNAVAILABLE"
    # 발송가능: 소견확정이고 발송 상태가 없음
    AVAILABLE = "AVAILABLE"
    # 발송예약
    WAIT = "WAIT"
    # 발송성공
    SUCCESS = "SUCCESS"
    # 발송실패
    FAIL = "FAIL"
    # 발송취소
    CANCEL = "CANCEL"


class EvaluationSendAction(StrEnum):
    """유소견 발송 예약 이력의 사건 (기존과 같은 값).

    예약 줄 하나가 등록 사건과 끝난 사건 둘로 펼쳐지므로 예약 상태와 값이 다르다.
    """

    # 등록
    REGISTERED = "REGISTERED"
    # 발송 성공
    SENT = "SENT"
    # 발송 실패
    FAILED = "FAILED"
    # 취소 (날짜를 바꿔도 옛 예약은 취소로 남는다)
    CANCELLED = "CANCELLED"


class EvaluationListDateType(StrEnum):
    """유소견 현황 목록 기간의 기준 (기존 화면의 두 값과 같음)."""

    # 등록일기준: 유소견 수정 시각, 없으면 처음 만든 시각
    CREATED = "CREATED"
    # 검진완료일기준: 검진일
    DONE_AT = "DONE_AT"


class FollowUpReportDateType(StrEnum):
    """추적관찰 목록 기간의 기준 (기존 이름과 같음)."""

    # 등록일기준: 등록(수정)일시 = 발송 쪽 수정 시각, 없으면 처음 만든 시각
    CREATED = "CREATED"
    # 검진완료일기준: 검진일
    DONE_AT = "DONE_AT"
    # 발송일기준: 발송(예정)일
    SEND_AT = "SEND_AT"


class MemoWriterType(StrEnum):
    """검진 결과 메모를 쓴 쪽 (기존과 같은 값). 서버가 계정 역할로 정한다."""

    # 관리자
    ADMIN = "ADMIN"
    # 병원 담당자
    HOSPITAL = "HOSPITAL"
