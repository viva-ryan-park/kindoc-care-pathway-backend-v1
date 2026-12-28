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
    """예약 방식."""

    # 착한의사
    ADOC = "ADOC"
    # 현장
    WALK_IN = "WALK_IN"
    # 기업
    PLATFORM = "PLATFORM"


class SendState(StrEnum):
    """발송 상태. 발송예약 전에는 값이 없다."""

    # 발송예약
    WAIT = "WAIT"
    # 발송성공
    SUCCESS = "SUCCESS"
    # 발송실패
    FAIL = "FAIL"
    # 발송취소
    CANCEL = "CANCEL"


class EvaluationState(StrEnum):
    """유소견 상태."""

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


# 유소견 확정 뒤 구간. 시스템(AI 요청·콜백)은 이 상태를 덮지 않는다.
CONFIRMED_EVALUATION_STATES = frozenset(
    {EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT}
)

# 검사값이 바뀌면 확정 후 결과 변경을 켜는 상태. 모두 발송은 다시 보내야 하는 일이라 넣지 않는다.
CHANGE_MARKED_EVALUATION_STATES = frozenset({EvaluationState.AI_CONFIRM, EvaluationState.SENDING})


class SummaryKind(StrEnum):
    """소견 한 줄이 어떤 소견인지. 지금은 병원 소견만 있다."""

    # 병원 소견 (개별 등록·수정의 hospitalSummary, 엑셀의 병원 소견 칸)
    HUMAN_PRIMARY = "HUMAN_PRIMARY"


class DispatchStateType(StrEnum):
    """상태 이력 한 줄이 어느 상태를 바꾼 것인지."""

    # 발송 상태 (SendState)
    SEND = "SEND"
    # 유소견 상태 (EvaluationState)
    EVALUATION = "EVALUATION"


class EvaluationLevel(StrEnum):
    """유소견 판정 등급. AI 서버와는 숫자(1~3)로 주고받는다."""

    # 낮음 (AI 서버 값 1)
    LOW = "LOW"
    # 중간 (AI 서버 값 2)
    MEDIUM = "MEDIUM"
    # 높음 (AI 서버 값 3)
    HIGH = "HIGH"


class EvaluationSendStatus(StrEnum):
    """유소견 안내 발송 예약 한 줄의 상태. 기존은 숫자(1~4)였다.

    예약 한 줄은 RESERVED 에서 나머지 하나로 한 번만 바뀐다. 날짜를 바꾸면 줄을 CANCEL 로 닫고
    새 줄을 만든다.
    """

    # 예약 (기존 1)
    RESERVED = "RESERVED"
    # 발송 성공 (기존 2)
    SUCCESS = "SUCCESS"
    # 발송 실패 (기존 3)
    FAIL = "FAIL"
    # 취소 (기존 4)
    CANCEL = "CANCEL"


class FollowUpSendState(StrEnum):
    """추적관찰 목록의 발송 상태. 발송 상태가 없는 건은 발송가능이다."""

    # 발송가능: 발송 상태가 없음. 검진 결과를 등록하면 바로 이 상태다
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
    """유소견 발송 예약 이력의 사건.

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
    """유소견 현황 목록 기간의 기준."""

    # 등록일기준: 유소견 수정 시각, 없으면 처음 만든 시각
    CREATED = "CREATED"
    # 검진완료일기준: 검진일
    DONE_AT = "DONE_AT"


class FollowUpReportDateType(StrEnum):
    """추적관찰 목록 기간의 기준."""

    # 등록일기준: 등록(수정)일시
    CREATED = "CREATED"
    # 검진완료일기준: 검진일
    DONE_AT = "DONE_AT"
    # 발송일기준: 발송(예정)일
    SEND_AT = "SEND_AT"


class EndoscopyType(StrEnum):
    """추적관찰 보고서에서 내시경 판독문을 나누는 구분."""

    # 위내시경
    GASTROSCOPY = "GASTROSCOPY"
    # 대장내시경. 위 + 대장 수면내시경도 여기에 든다
    COLONOSCOPY = "COLONOSCOPY"


class MemoWriterType(StrEnum):
    """검진 결과 메모를 쓴 쪽. 서버가 계정 역할로 정한다."""

    # 관리자
    ADMIN = "ADMIN"
    # 병원 담당자
    HOSPITAL = "HOSPITAL"
