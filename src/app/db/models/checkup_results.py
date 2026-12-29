from typing import Any

from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.db.models.checkup_centers import CheckupCenter
from app.db.models.checkup_items import SmallCheckup, SmallCheckupCriteria
from app.db.models.evaluation_standards import EvaluationCenterDefaultText, EvaluationDefaultText
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    EvaluationCancelReason,
    EvaluationCycleSource,
    EvaluationEventType,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationRequiredTextSource,
    EvaluationReviewStatus,
    EvaluationSendDateSource,
    EvaluationSendStatus,
    EvaluationState,
    MemoWriterType,
    ReservationType,
    SendState,
    SummaryKind,
)


class CheckupResult(Model, BaseMixin):
    """검진 결과 한 건.

    병원 소견은 CheckupResultSummary 에 둔다.
    """

    target_name = fields.CharField(max_length=50, default="", description="수검자 이름")
    target_gender = fields.SmallIntField(null=True, description="수검자 성별. 1 남, 2 여")
    target_birthday = fields.DateField(null=True, description="수검자 생년월일")
    center: fields.ForeignKeyRelation[CheckupCenter] = fields.ForeignKeyField(
        "models.CheckupCenter",
        related_name="checkup_results",
        on_delete=fields.RESTRICT,
        description="검진 센터",
    )
    center_id: int
    checkup_type = fields.CharEnumField(CheckupType, max_length=20, description="검진 타입")
    # 등록은 날짜만 받지만 일시로 둔다. 시각은 00:00 으로 들어간다.
    checkup_date = fields.DatetimeField(description="검진일")
    # 밖(AI 서버)에는 번호 대신 이 키를 보낸다.
    # 고유 제약이 인덱스를 겸한다. 콜백은 이 키로 찾는다.
    result_key = fields.CharField(
        max_length=36,
        unique=True,
        description="검진 결과 키 (UUID v4). AI 서버 요청·콜백 주소에 쓴다",
    )
    # 같은 결과인지 가르는 값. 연락처가 진행 상태 테이블에 있어
    # 여러 칸에 고유 제약을 걸 수 없으므로, 판단에 쓰는 값을 한 칸에 모은다.
    # 고유 제약으로 동시에 온 같은 결과 등록을 막는다. 먼저 조회만 하면 둘 다 통과할 수 있다.
    identity_key = fields.CharField(
        max_length=64,
        unique=True,
        description="같은 결과 판단 값. 이름·성별·생년월일·연락처·센터·검진일의 SHA-256",
    )

    class Meta:
        table = "checkup_results"


class CheckupResultDetail(Model, BaseMixin):
    """검진 결과의 소분류별 값.

    허용 범위는 복사하지 않는다. 등록 당시 해석 기준 행을 가리킨다.
    해석 기준은 바꿀 때 새 행을 넣으므로 그때의 범위가 그대로 남는다.
    """

    checkup_result: fields.ForeignKeyRelation[CheckupResult] = fields.ForeignKeyField(
        "models.CheckupResult",
        related_name="details",
        on_delete=fields.CASCADE,
        description="검진 결과",
    )
    checkup_result_id: int
    small_checkup: fields.ForeignKeyNullableRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="result_details",
        null=True,
        on_delete=fields.SET_NULL,
        description="소분류",
    )
    small_checkup_id: int | None
    small_checkup_criteria: fields.ForeignKeyNullableRelation[SmallCheckupCriteria] = (
        fields.ForeignKeyField(
            "models.SmallCheckupCriteria",
            related_name="result_details",
            null=True,
            on_delete=fields.SET_NULL,
            description="등록 당시 해석 기준",
        )
    )
    small_checkup_criteria_id: int | None
    # 수치뿐 아니라 문장이 올 수 있어 TEXT 다. 값이 없으면 빈 문자열이다.
    value = fields.TextField(description="결과 값. 값이 없으면 빈 문자열")
    unit = fields.CharField(max_length=30, default="", description="등록 당시 소분류 단위")
    is_positive = fields.BooleanField(null=True, description="등록 당시 해석 기준의 정성 기준")
    is_warning = fields.BooleanField(
        default=False, description="등록할 때 기준 범위를 벗어났는지 계산한 값"
    )

    class Meta:
        table = "checkup_result_details"


class CheckupResultDispatch(Model, BaseMixin):
    """검진 결과 한 건의 진행 상태.

    추적관찰 보고서, 유소견 현황 목록의 한 줄이다. 검진 결과 하나에 한 줄이다.
    수검자·센터·검진 타입·검진일은 검진 결과에서 읽는다.
    """

    checkup_result: fields.OneToOneRelation[CheckupResult] = fields.OneToOneField(
        "models.CheckupResult",
        related_name="dispatch",
        on_delete=fields.CASCADE,
        description="검진 결과",
    )
    checkup_result_id: int
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_dispatches",
        null=True,
        on_delete=fields.SET_NULL,
        description="최근 작성자",
    )
    account_id: int | None
    resv_type = fields.CharEnumField(ReservationType, max_length=20, description="예약 방식")
    target_phone = fields.CharField(max_length=50, description="수검자 연락처. 발송에 쓴다")
    is_third_party = fields.BooleanField(default=True, description="정보제공동의")
    send_state = fields.CharEnumField(
        SendState,
        max_length=20,
        null=True,
        db_index=True,
        description="발송 상태. 발송예약 전에는 비어 있다",
    )
    send_date = fields.DateField(null=True, description="발송(예정)일")
    # 사람이 한 일만 넣는다. AI 응답·배치 같은 시스템 처리와 유소견 쪽 수정은 바꾸지 않는다.
    last_edited_at = fields.DatetimeField(
        auto_now_add=True,
        description="등록(수정)일시. 등록, 결과 수정, 발송 예약·취소 중 가장 최근 시각",
    )
    evaluation_state = fields.CharEnumField(
        EvaluationState,
        max_length=20,
        default=EvaluationState.REGISTERED,
        db_index=True,
        description="유소견 상태",
    )
    evaluation_edited_at = fields.DatetimeField(
        null=True, description="관리자가 유소견을 마지막으로 바꾼 시각"
    )
    # 형식 {종류}_{KST 날짜}_{uuid4 hex} (최대 46자). 콜백에 실려 오면 최신 요청인지 본다.
    evaluation_transaction_id = fields.CharField(
        max_length=64, null=True, description="AI 서버에 마지막으로 보낸 유소견 요청 번호"
    )

    class Meta:
        table = "checkup_result_dispatches"


class CheckupResultSummary(Model, BaseMixin):
    """병원 소견.

    고치지 않고 바뀔 때마다 줄을 더한다. 가장 최근 줄이 지금 병원 소견이고, 지우면 빈 글을 더한다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="summaries",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    summary = fields.TextField(description="소견 내용")
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_summaries",
        null=True,
        on_delete=fields.SET_NULL,
        description="쓴 사람",
    )
    account_id: int | None
    status = fields.CharEnumField(
        SummaryKind, max_length=20, null=True, db_index=True, description="소견 구분"
    )

    class Meta:
        table = "checkup_result_summaries"


class CheckupResultEvaluation(Model, BaseMixin):
    """유소견 판정 결과.

    AI 판정 콜백이 올 때마다 그 결과의 줄을 모두 지우고 새로 넣는다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluations",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluations",
        on_delete=fields.RESTRICT,
        description="판정한 검사항목(소분류)",
    )
    small_checkup_id: int
    level = fields.CharEnumField(
        EvaluationLevel,
        max_length=10,
        null=True,
        db_index=True,
        description="판정 등급. 비어 있으면 AI 가 판정하지 못한 항목",
    )
    ai_level = fields.CharEnumField(
        EvaluationLevel,
        max_length=10,
        null=True,
        description="AI 가 낸 판정 등급. 사람이 level 을 바꿔도 그대로 둔다",
    )
    origin_value = fields.TextField(null=True, description="검진결과 값")
    ai_ref_value = fields.TextField(null=True, description="판정 참고치")
    ai_ref_unit = fields.CharField(max_length=255, null=True, description="판정 참고치 단위")
    # AI 가 보낸 값을 그대로 둔다. 모르는 값도 받으려고 enum 칸을 쓰지 않는다.
    fail_reason = fields.CharField(
        max_length=50, null=True, description="AI 판정 실패 사유. ai_unresolved, out_of_range 등"
    )

    class Meta:
        table = "checkup_result_evaluations"


class CheckupResultEvaluationState(Model, BaseMixin):
    """유소견 검사 하나의 지금 검토·발송 상태. 진행 상태와 검사항목마다 한 줄이다.

    판정 결과는 AI 콜백마다 지우고 새로 넣는다. 그래도 남아야 하는 상태라 따로 둔다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_states",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluation_states",
        on_delete=fields.RESTRICT,
        description="판정한 검사항목(소분류)",
    )
    small_checkup_id: int
    review_status = fields.CharEnumField(
        EvaluationReviewStatus,
        max_length=20,
        default=EvaluationReviewStatus.PENDING,
        description="검토 상태",
    )
    reviewed_at = fields.DatetimeField(null=True, description="검토한 시각")
    reviewed_by: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="reviewed_evaluation_states",
        null=True,
        on_delete=fields.SET_NULL,
        description="검토한 사람",
    )
    reviewed_by_id: int | None
    send_status = fields.CharEnumField(
        EvaluationItemSendStatus,
        max_length=20,
        default=EvaluationItemSendStatus.NONE,
        description="지금 발송 상태",
    )
    send_date = fields.DateField(
        null=True, description="지금 예약이나 마지막 예약의 발송일 (KST). 미예약이면 비어 있다"
    )
    send_round = fields.IntField(default=0, description="발송에 성공한 횟수")
    sent_level = fields.CharEnumField(
        EvaluationLevel, max_length=10, null=True, description="마지막으로 보낼 때의 판정 등급"
    )
    cancel_reason = fields.CharEnumField(
        EvaluationCancelReason, max_length=20, null=True, description="예약을 취소한 까닭"
    )

    class Meta:
        table = "checkup_result_evaluation_states"
        unique_together = (("dispatch_id", "small_checkup_id"),)


class CheckupResultEvaluationEvent(Model, BaseMixin):
    """유소견 변경 이벤트. 더하기만 하고 고치지 않는다. created_at 이 일어난 시각이다."""

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_events",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    small_checkup: fields.ForeignKeyNullableRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluation_events",
        null=True,
        on_delete=fields.RESTRICT,
        description="검사항목(소분류). 등록·분류처럼 수검자 단위 이벤트면 비어 있다",
    )
    small_checkup_id: int | None
    event_type = fields.CharEnumField(EvaluationEventType, max_length=30, description="이벤트 종류")
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_evaluation_events",
        null=True,
        on_delete=fields.SET_NULL,
        description="바꾼 사람. 시스템 처리면 비어 있다",
    )
    account_id: int | None
    request_id = fields.CharField(
        max_length=36, db_index=True, description="요청 번호. 한 요청에서 생긴 이벤트는 같다"
    )
    detail: dict[str, Any] = fields.JSONField(
        default=dict, description="바뀌기 전·뒤 값 같은 상세 내용"
    )

    class Meta:
        table = "checkup_result_evaluation_events"


class CheckupResultEvaluationGuide(Model, BaseMixin):
    """유소견 검사 하나의 병원 안내. 검토를 확정할 때 만든다.

    시스템 문구나 병원 기본 문구가 나중에 바뀌어도 확정한 안내는 그대로다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_guides",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluation_guides",
        on_delete=fields.RESTRICT,
        description="판정한 검사항목(소분류)",
    )
    small_checkup_id: int
    applied_default_text: fields.ForeignKeyRelation[EvaluationDefaultText] = fields.ForeignKeyField(
        "models.EvaluationDefaultText",
        related_name="checkup_result_evaluation_guides",
        on_delete=fields.RESTRICT,
        description="확정할 때의 시스템 기본 문구",
    )
    applied_default_text_id: int
    applied_center_default_text: fields.ForeignKeyNullableRelation[EvaluationCenterDefaultText] = (
        fields.ForeignKeyField(
            "models.EvaluationCenterDefaultText",
            related_name="checkup_result_evaluation_guides",
            null=True,
            on_delete=fields.RESTRICT,
            description="확정할 때의 병원 기본 문구. 없으면 비어 있다",
        )
    )
    applied_center_default_text_id: int | None
    required_text = fields.TextField(description="필수 문구")
    required_text_source = fields.CharEnumField(
        EvaluationRequiredTextSource, max_length=20, description="필수 문구가 어디서 왔는지"
    )
    additional_text = fields.CharField(max_length=200, null=True, description="추가 문구")
    updated_by: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_evaluation_guides",
        null=True,
        on_delete=fields.SET_NULL,
        description="마지막으로 바꾼 사람",
    )
    updated_by_id: int | None

    class Meta:
        table = "checkup_result_evaluation_guides"
        unique_together = (("dispatch_id", "small_checkup_id"),)


class CheckupResultEvaluationFollowup(Model, BaseMixin):
    """유소견 검사 하나의 추적 주기와 발송일 설정. 검토를 확정할 때 만든다."""

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_followups",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluation_followups",
        on_delete=fields.RESTRICT,
        description="판정한 검사항목(소분류)",
    )
    small_checkup_id: int
    cycle_months = fields.SmallIntField(
        description="검진일부터 다시 검사할 때까지의 개월 수. 0 은 즉시"
    )
    lead_days = fields.SmallIntField(description="다시 검사할 날보다 먼저 안내를 보내는 일수")
    cycle_source = fields.CharEnumField(
        EvaluationCycleSource, max_length=20, description="주기를 누가 정했는지"
    )
    custom_send_date = fields.DateField(
        null=True, description="직접 지정한 발송일 (KST). 비어 있으면 주기로 계산한다"
    )
    updated_by: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_evaluation_followups",
        null=True,
        on_delete=fields.SET_NULL,
        description="마지막으로 바꾼 사람",
    )
    updated_by_id: int | None

    class Meta:
        table = "checkup_result_evaluation_followups"
        unique_together = (("dispatch_id", "small_checkup_id"),)


class CheckupResultEvaluationDoctorNote(Model, BaseMixin):
    """유소견 검사 하나의 의료진 소견. 병원 내부용이라 수검자에게 보이지 않는다.

    소견을 비우면 줄을 지운다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_doctor_notes",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluation_doctor_notes",
        on_delete=fields.RESTRICT,
        description="판정한 검사항목(소분류)",
    )
    small_checkup_id: int
    doctor_note = fields.TextField(description="의료진 소견")
    updated_by: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_evaluation_doctor_notes",
        null=True,
        on_delete=fields.SET_NULL,
        description="마지막으로 바꾼 사람",
    )
    updated_by_id: int | None

    class Meta:
        table = "checkup_result_evaluation_doctor_notes"
        unique_together = (("dispatch_id", "small_checkup_id"),)


class CheckupResultEvaluationSendSchedule(Model, BaseMixin):
    """유소견 안내 발송 예약.

    한 줄이 발송 시도 한 번이다. 날짜를 바꾸면 예약 중인 줄을 CANCEL 로 닫고 새 줄을 만들고, 넣지
    못한 줄(FAIL_RETRY)을 다시 시도할 때도 새 줄을 만든다. 그래서 쌓인 줄이 곧 이력이고,
    검사항목마다 가장 나중 줄이 지금 상태다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_send_schedules",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    # 판정 결과 줄이 아니라 소분류를 가리킨다. 판정 결과는 AI 콜백마다 지우고 새로 넣는다.
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="checkup_result_evaluation_send_schedules",
        on_delete=fields.RESTRICT,
        description="안내할 검사항목(소분류)",
    )
    small_checkup_id: int
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_evaluation_send_schedules",
        null=True,
        on_delete=fields.SET_NULL,
        description="예약한 사람. 시스템 처리면 비어 있다",
    )
    account_id: int | None
    send_date = fields.DateField(description="발송일 (KST)")
    status = fields.CharEnumField(
        EvaluationSendStatus,
        max_length=10,
        default=EvaluationSendStatus.RESERVED,
        description="예약 상태",
    )
    claimed_at = fields.DatetimeField(
        null=True,
        description="메시지허브에 넣으려고 집은 시각. 있으면 예약을 바꾸거나 취소할 수 없다",
    )
    msghub_registered_at = fields.DatetimeField(
        null=True, description="메시지허브에 넣은 시각. 집었는데 비어 있으면 들어갔는지 모른다"
    )
    # 아래 값은 예약할 때 그대로 옮겨 둔다. 그 뒤에 판정이나 주기가 바뀌어도 고치지 않는다.
    level = fields.CharEnumField(
        EvaluationLevel, max_length=10, null=True, description="예약할 때의 판정 등급"
    )
    cycle_months = fields.SmallIntField(null=True, description="예약할 때의 추적 주기(개월)")
    lead_days = fields.SmallIntField(null=True, description="예약할 때의 먼저 보내는 일수")
    send_date_source = fields.CharEnumField(
        EvaluationSendDateSource, max_length=20, null=True, description="발송일을 어떻게 정했는지"
    )
    planned_send_round = fields.IntField(
        null=True, description="예정 차수. 이 예약이 성공하면 몇 번째 발송인지"
    )
    template_code = fields.CharField(max_length=50, null=True, description="알림톡 템플릿 코드")
    fail_reason = fields.TextField(null=True, description="발송 실패 사유")

    class Meta:
        table = "checkup_result_evaluation_send_schedules"
        # 발송할 예약 찾기, 결과 한 건의 검사항목별 줄 찾기
        indexes = (("status", "send_date"), ("dispatch_id", "small_checkup_id"))


class FollowUpReportSendSchedule(Model, BaseMixin):
    """추적관찰 보고서 발송 예약.

    한 줄이 발송 시도 한 번이다. 날짜를 바꾸면 예약 중인 줄을 CANCEL 로 닫고 새 줄을 만들고, 넣지
    못한 줄(FAIL_RETRY)을 다시 시도할 때도 새 줄을 만든다. 가장 나중 줄의 상태가 진행 상태의
    send_state 와 같다. 화면은 진행 상태를 보고, 이 줄은 발송 작업이 쓴다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="follow_up_report_send_schedules",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="follow_up_report_send_schedules",
        null=True,
        on_delete=fields.SET_NULL,
        description="예약한 사람. 시스템 처리면 비어 있다",
    )
    account_id: int | None
    send_date = fields.DateField(description="발송일 (KST)")
    status = fields.CharEnumField(
        SendState, max_length=10, default=SendState.WAIT, description="예약 상태"
    )
    claimed_at = fields.DatetimeField(
        null=True,
        description="메시지허브에 넣으려고 집은 시각. 있으면 예약을 바꾸거나 취소할 수 없다",
    )
    msghub_registered_at = fields.DatetimeField(
        null=True, description="메시지허브에 넣은 시각. 집었는데 비어 있으면 들어갔는지 모른다"
    )

    class Meta:
        table = "follow_up_report_send_schedules"
        # 발송할 예약 찾기
        indexes = (("status", "send_date"),)


class CheckupResultMemo(Model, BaseMixin):
    """검진 결과 메모.

    고치지 않고 쓰기·지우기만 한다. 작성 구분은 서버가 계정 역할로 정한다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="memos",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    account: fields.ForeignKeyRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_memos",
        on_delete=fields.CASCADE,
        description="쓴 사람",
    )
    account_id: int
    memo = fields.TextField(null=True, description="메모 내용")
    writer_type = fields.CharEnumField(
        MemoWriterType, max_length=10, db_index=True, description="쓴 쪽. 관리자 또는 병원"
    )

    class Meta:
        table = "checkup_result_memos"


class CheckupResultDispatchStateLog(Model, BaseMixin):
    """발송·유소견 상태 이력.

    created_at 이 바꾼 시각이다. 상태를 두 칸으로 나눠 어느 상태인지 state_type 으로 구분한다.
    """

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="state_logs",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="checkup_result_dispatch_state_logs",
        null=True,
        on_delete=fields.SET_NULL,
        description="바꾼 사람. 시스템 처리면 비어 있다",
    )
    account_id: int | None
    state_type = fields.CharEnumField(
        DispatchStateType,
        max_length=20,
        description="바꾼 상태. SEND 발송, EVALUATION 유소견",
    )
    # 두 enum 가운데 하나라 문자열로 둔다. state_type 이 SEND 면 FollowUpSendState
    # (등록하면 AVAILABLE, 그 뒤는 SendState 와 같은 값), EVALUATION 이면 EvaluationState.
    state = fields.CharField(max_length=30, description="바뀐 뒤 상태")
    send_date = fields.DateField(null=True, description="발송 예약할 때 고른 날짜")

    class Meta:
        table = "checkup_result_dispatch_state_logs"
