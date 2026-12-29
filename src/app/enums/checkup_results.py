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
    """추적관찰 보고서의 발송 상태. 진행 상태와 발송 예약 줄이 함께 쓴다.

    진행 상태는 발송예약 전에 값이 없다.
    """

    # 발송예약
    WAIT = "WAIT"
    # 발송성공
    SUCCESS = "SUCCESS"
    # 발송실패
    FAIL = "FAIL"
    # 발송실패(재시도): 메시지허브에 넣지 못해 다시 시도할 실패
    FAIL_RETRY = "FAIL_RETRY"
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

# 아직 분류가 끝나지 않은 구간
CLASSIFYING_EVALUATION_STATES = frozenset(
    {EvaluationState.REGISTERED, EvaluationState.AI_PROCESSING}
)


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

    예약 한 줄은 RESERVED 에서 나머지 하나로 한 번 바뀐다. 날짜를 바꾸면 예약 중인 줄을 CANCEL 로
    닫고 새 줄을 만든다.
    """

    # 예약 (기존 1)
    RESERVED = "RESERVED"
    # 발송 성공 (기존 2)
    SUCCESS = "SUCCESS"
    # 발송 실패 (기존 3). 다시 시도하지 않는다
    FAIL = "FAIL"
    # 취소 (기존 4)
    CANCEL = "CANCEL"


class EvaluationReviewStatus(StrEnum):
    """유소견 검사 하나의 검토 상태."""

    # 검토 전
    PENDING = "PENDING"
    # 검토 완료. 판정이 없으면 확인불가로 닫은 것이다
    CONFIRMED = "CONFIRMED"


class EvaluationItemSendStatus(StrEnum):
    """유소견 검사 하나의 지금 발송 상태.

    EvaluationSendStatus 는 예약 한 줄의 상태이고, 이 값은 그 검사의 지금 상태다.
    """

    # 미예약
    NONE = "NONE"
    # 발송예약
    SCHEDULED = "SCHEDULED"
    # 발송완료
    SENT = "SENT"
    # 발송실패
    FAILED = "FAILED"
    # 발송취소
    CANCELED = "CANCELED"


class EvaluationCancelReason(StrEnum):
    """유소견 발송 예약을 취소한 까닭."""

    # 담당자가 직접 취소
    DIRECT = "DIRECT"
    # 판정을 바꿔 시스템이 취소. 발송 상태는 미예약으로 돌아간다
    JUDGMENT_CHANGE = "JUDGMENT_CHANGE"
    # 다시 분류해 시스템이 취소
    RECLASSIFY = "RECLASSIFY"


class EvaluationEventType(StrEnum):
    """유소견 변경 이벤트의 종류."""

    # 결과 등록
    REGISTERED = "REGISTERED"
    # 분류 성공
    CLASSIFIED = "CLASSIFIED"
    # 분류실패
    CLASSIFY_FAILED = "CLASSIFY_FAILED"
    # 검토
    REVIEWED = "REVIEWED"
    # 판정 변경
    JUDGMENT_CHANGED = "JUDGMENT_CHANGED"
    # 발송 예약
    SCHEDULED = "SCHEDULED"
    # 발송 예약 변경
    RESCHEDULED = "RESCHEDULED"
    # 발송 예약 취소
    CANCELED = "CANCELED"
    # 발송 성공
    SENT = "SENT"
    # 발송 실패
    SEND_FAILED = "SEND_FAILED"
    # 병원 안내 필수 문구 변경
    REQUIRED_TEXT_CHANGED = "REQUIRED_TEXT_CHANGED"
    # 병원 안내 추가 문구 변경
    ADDITIONAL_TEXT_CHANGED = "ADDITIONAL_TEXT_CHANGED"
    # 병원 기본 문구 저장
    CENTER_DEFAULT_TEXT_SAVED = "CENTER_DEFAULT_TEXT_SAVED"
    # 추적 주기·발송일 변경
    FOLLOWUP_CHANGED = "FOLLOWUP_CHANGED"


class EvaluationClassifyFailReason(StrEnum):
    """분류실패가 된 까닭. 분류실패 이벤트의 상세 내용에 넣는다."""

    # AI 가 모든 검사를 판정하지 못함
    ALL_UNRESOLVED = "ALL_UNRESOLVED"
    # AI 가 처리하지 못했고 판정할 검사도 없음
    PROCESSING_FAILED = "PROCESSING_FAILED"


class EvaluationRequiredTextSource(StrEnum):
    """유소견 병원 안내의 필수 문구가 어디서 왔는지."""

    # 시스템 기본 문구
    DEFAULT = "DEFAULT"
    # 병원 기본 문구
    CENTER_DEFAULT = "CENTER_DEFAULT"
    # 담당자가 직접 고친 문구
    CUSTOM = "CUSTOM"


class EvaluationCycleSource(StrEnum):
    """유소견 추적 주기를 누가 정했는지."""

    # 검사와 판정 등급의 기본 주기
    DEFAULT = "DEFAULT"
    # 담당자가 고른 주기
    SELECTED = "SELECTED"


class EvaluationSendDateSource(StrEnum):
    """유소견 안내의 발송일을 어떻게 정했는지."""

    # 기본 주기로 계산
    DEFAULT_CYCLE = "DEFAULT_CYCLE"
    # 담당자가 고른 주기로 계산
    SELECTED_CYCLE = "SELECTED_CYCLE"
    # 담당자가 날짜를 직접 지정
    CUSTOM = "CUSTOM"


class EvaluationSendDatePreset(StrEnum):
    """오늘부터 세는 발송일 선택지."""

    # 내일
    TOMORROW = "TOMORROW"
    # 2주 뒤
    TWO_WEEKS = "TWO_WEEKS"
    # 1개월 뒤
    ONE_MONTH = "ONE_MONTH"


class EvaluationReviewBlockReason(StrEnum):
    """유소견 검사 하나를 확정하거나 판정을 바꿀 수 없는 까닭."""

    # 검사별 상태가 만들어지지 않음
    STATE_NOT_READY = "STATE_NOT_READY"
    # 화면이 본 판정과 지금 판정이 다름
    LEVEL_CHANGED = "LEVEL_CHANGED"
    # 이미 같은 판정으로 검토했거나 확인불가로 닫음
    ALREADY_REVIEWED = "ALREADY_REVIEWED"
    # 판정이 있어 확인불가로 닫을 수 없음
    LEVEL_EXISTS = "LEVEL_EXISTS"
    # 메시지허브에 넣으려고 집은 예약의 발송 결과를 기다림
    SEND_RESULT_PENDING = "SEND_RESULT_PENDING"
    # 화면이 본 예약과 지금 예약이 다름
    SCHEDULE_CHANGED = "SCHEDULE_CHANGED"
    # 화면이 본 안내 문구와 지금 문구의 내용이 다름
    GUIDE_TEXT_CHANGED = "GUIDE_TEXT_CHANGED"
    # 확정할 때 쓸 안내 문구나 추적 주기 기준이 없음
    STANDARD_MISSING = "STANDARD_MISSING"


class EvaluationScheduleBlockReason(StrEnum):
    """유소견 검사 하나의 발송을 예약하거나 바꿀 수 없는 까닭."""

    # 검토 전
    NOT_REVIEWED = "NOT_REVIEWED"
    # 같은 판정으로 이미 발송함
    ALREADY_SENT = "ALREADY_SENT"
    # 메시지허브에 넣으려고 집은 예약의 발송 결과를 기다림
    SEND_RESULT_PENDING = "SEND_RESULT_PENDING"
    # 직접 지정한 발송일이 지나 다시 골라야 함
    DATE_RESELECT_REQUIRED = "DATE_RESELECT_REQUIRED"


class EvaluationScheduleRejectReason(StrEnum):
    """유소견 검사 하나의 발송 예약 요청을 받지 않은 까닭."""

    # 검사별 상태가 만들어지지 않음
    STATE_NOT_READY = "STATE_NOT_READY"
    # 검토 전
    NOT_REVIEWED = "NOT_REVIEWED"
    # 화면이 본 발송 상태와 지금 발송 상태가 다름
    SEND_STATUS_CHANGED = "SEND_STATUS_CHANGED"
    # 같은 판정으로 이미 발송함
    ALREADY_SENT = "ALREADY_SENT"
    # 화면이 본 판정과 지금 판정이 다름
    LEVEL_CHANGED = "LEVEL_CHANGED"
    # 화면이 본 예약과 지금 예약이 다름
    SCHEDULE_CHANGED = "SCHEDULE_CHANGED"
    # 화면이 본 추적 설정이 그사이 바뀜
    FOLLOWUP_CHANGED = "FOLLOWUP_CHANGED"
    # 추적 주기 기준이 없음
    STANDARD_MISSING = "STANDARD_MISSING"
    # 즉시와 1개월은 기준 주기일 때만 고를 수 있음
    CYCLE_NOT_ALLOWED = "CYCLE_NOT_ALLOWED"
    # 고른 주기로 계산한 발송일과 다름
    SEND_DATE_MISMATCH = "SEND_DATE_MISMATCH"
    # 메시지허브에 넣으려고 집은 예약의 발송 결과를 기다림
    SEND_RESULT_PENDING = "SEND_RESULT_PENDING"


class EvaluationGuideRejectReason(StrEnum):
    """유소견 검사 하나의 안내 수정을 받지 않은 까닭."""

    # 화면이 본 판정과 지금 판정이 다름
    LEVEL_CHANGED = "LEVEL_CHANGED"
    # 분류나 검토가 끝나지 않음
    NOT_REVIEWED = "NOT_REVIEWED"
    # 확정한 안내가 저장돼 있지 않음
    GUIDE_NOT_READY = "GUIDE_NOT_READY"
    # 화면이 본 안내가 그사이 바뀜
    GUIDE_CHANGED = "GUIDE_CHANGED"
    # 화면이 본 병원 기본 문구가 그사이 바뀜
    CENTER_DEFAULT_CHANGED = "CENTER_DEFAULT_CHANGED"
    # 시스템 기본 문구가 없음
    STANDARD_MISSING = "STANDARD_MISSING"


class EvaluationPatientState(StrEnum):
    """유소견 현황에 보이는 수검자 한 명의 상태. 저장하지 않고 계산한다."""

    # 결과등록
    REGISTERED = "REGISTERED"
    # 분류중
    CLASSIFYING = "CLASSIFYING"
    # 분류실패
    CLASSIFY_FAILED = "CLASSIFY_FAILED"
    # 판정할 검사나 판정이 없음. 목록에서 뺀다
    NO_FINDINGS = "NO_FINDINGS"
    # 검토 필요
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    # 미예약: 모두 검토했고 예약한 검사가 없음
    UNSCHEDULED = "UNSCHEDULED"
    # 발송관리중
    SENDING = "SENDING"
    # 발송완료: 취소한 검사를 뺀 모두를 보냄
    ALL_SENT = "ALL_SENT"


class EvaluationListChip(StrEnum):
    """유소견 현황 목록의 필터 칩. 한 수검자가 여러 칩에 들 수 있다."""

    # 결과등록
    REGISTERED = "REGISTERED"
    # 분류중
    CLASSIFYING = "CLASSIFYING"
    # 분류실패
    CLASSIFY_FAILED = "CLASSIFY_FAILED"
    # 검토 필요: 검토할 검사가 하나라도 있음
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    # 검토 완료: 검토할 검사가 하나도 없음
    REVIEWED = "REVIEWED"
    # 미예약
    UNSCHEDULED = "UNSCHEDULED"
    # 발송예약
    SCHEDULED = "SCHEDULED"
    # 발송완료
    SENT = "SENT"
    # 발송실패
    FAILED = "FAILED"
    # 발송취소
    CANCELED = "CANCELED"


class EvaluationListTab(StrEnum):
    """유소견 현황 목록의 탭."""

    # 전체
    ALL = "ALL"
    # 분류
    CLASSIFY = "CLASSIFY"
    # 검토
    REVIEW = "REVIEW"
    # 발송
    SEND = "SEND"


# 탭에 있는 칩
EVALUATION_TAB_CHIPS = {
    EvaluationListTab.ALL: frozenset(EvaluationListChip),
    EvaluationListTab.CLASSIFY: frozenset(
        {
            EvaluationListChip.REGISTERED,
            EvaluationListChip.CLASSIFYING,
            EvaluationListChip.CLASSIFY_FAILED,
        }
    ),
    EvaluationListTab.REVIEW: frozenset(
        {EvaluationListChip.REVIEW_REQUIRED, EvaluationListChip.REVIEWED}
    ),
    EvaluationListTab.SEND: frozenset(
        {
            EvaluationListChip.UNSCHEDULED,
            EvaluationListChip.SCHEDULED,
            EvaluationListChip.SENT,
            EvaluationListChip.FAILED,
            EvaluationListChip.CANCELED,
        }
    ),
}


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
    # 발송실패(재시도): 메시지허브에 넣지 못해 다시 시도할 실패
    FAIL_RETRY = "FAIL_RETRY"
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
