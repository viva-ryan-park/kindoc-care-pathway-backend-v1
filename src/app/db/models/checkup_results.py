from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.db.models.checkup_centers import CheckupCenter
from app.db.models.checkup_items import SmallCheckup, SmallCheckupCriteria
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    EvaluationLevel,
    EvaluationSendStatus,
    EvaluationState,
    MemoWriterType,
    ReservationType,
    SendState,
    SummaryKind,
    SummaryState,
)


class CheckupResult(Model, BaseMixin):
    """검진 결과 한 건 (기존 checkup_results).

    기존의 회원 연결, 병원 이름 사본, MongoDB 원본 보존 칸, 병원 원본 소견 칸은 두지 않는다.
    종합소견은 CheckupResultSummary 에 둔다.
    """

    target_name = fields.CharField(max_length=50, default="", description="수검자 이름")
    target_gender = fields.SmallIntField(null=True, description="수검자 성별. 1 남, 2 여")
    target_birthday = fields.DateField(null=True, description="수검자 생년월일")
    # 기존은 외래키 없는 숫자였다. Pathway 에는 그 이유(칸 타입 차이)가 없다.
    center: fields.ForeignKeyRelation[CheckupCenter] = fields.ForeignKeyField(
        "models.CheckupCenter",
        related_name="checkup_results",
        on_delete=fields.RESTRICT,
        description="검진 센터",
    )
    center_id: int
    checkup_type = fields.CharEnumField(CheckupType, max_length=20, description="검진 타입")
    # 등록은 날짜만 받지만 기존처럼 일시로 둔다 (2026-12-17 결정). 시각은 00:00 으로 들어간다.
    checkup_date = fields.DatetimeField(description="검진일")
    # 밖(AI 서버)에는 번호 대신 이 키를 보낸다 (2026-12-18 결정). 기존은 MongoDB _id 였다.
    # 고유 제약이 인덱스를 겸한다. 콜백은 이 키로 찾는다.
    result_key = fields.CharField(
        max_length=36,
        unique=True,
        description="검진 결과 키 (UUID v4). AI 서버 요청·콜백 주소에 쓴다",
    )
    # 같은 결과인지 가르는 값 (2026-12-21 결정). 연락처가 진행 상태 테이블에 있어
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
    """검진 결과의 소분류별 값 (기존 checkup_result_details 와 같은 칸).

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
    """검진 결과 한 건의 진행 상태 (기존 checkup_result_dispatches).

    종합소견 생성, 추적관찰 보고서, 유소견 현황 목록의 한 줄이다. 검진 결과 하나에 한 줄이다.
    수검자·센터·검진 타입·검진일은 검진 결과에서 읽는다 (기존은 같은 값을 한 번 더 두었다).
    기존 state 한 칸은 summary_state 와 send_state 로 나눴다.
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
    # 규칙(.claude/rules/db.md)의 max_length=20 대신 30 이다. 기존 이름 AI_SUMMARY_PROCESSING 이
    # 21자라 그대로 쓰려고 늘렸다 (2026-12-17 결정).
    summary_state = fields.CharEnumField(
        SummaryState,
        max_length=30,
        default=SummaryState.REGISTERED,
        db_index=True,
        description="종합소견 상태",
    )
    send_state = fields.CharEnumField(
        SendState,
        max_length=20,
        null=True,
        db_index=True,
        description="발송 상태. 발송예약 전에는 비어 있다",
    )
    send_date = fields.DateField(null=True, description="발송(예정)일")
    # 관리자가 조작한 시각만 넣는다. AI 응답·배치 같은 시스템 처리는 바꾸지 않는다.
    summary_edited_at = fields.DatetimeField(
        null=True, description="관리자가 종합소견을 마지막으로 바꾼 시각"
    )
    send_edited_at = fields.DatetimeField(
        null=True, description="관리자가 발송을 마지막으로 바꾼 시각"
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
    # 기존 형식 {종류}_{KST 날짜}_{uuid4 hex} (최대 46자). 콜백에 실려 오면 최신 요청인지 본다.
    transaction_id = fields.CharField(
        max_length=64, null=True, description="AI 서버에 마지막으로 보낸 요청 번호"
    )
    # 소견생성중 재생성 대기(10분)를 여기서부터 센다 (2026-12-18 결정).
    ai_requested_at = fields.DatetimeField(null=True, description="AI 서버에 마지막으로 보낸 시각")
    # 유소견 콜백이 최신 요청인지 본다. 종합소견 재생성은 이 칸을 바꾸지 않는다 (2026-12-18 결정).
    evaluation_transaction_id = fields.CharField(
        max_length=64, null=True, description="AI 서버에 마지막으로 보낸 유소견 요청 번호"
    )

    class Meta:
        table = "checkup_result_dispatches"


class CheckupResultSummary(Model, BaseMixin):
    """종합소견 (기존 checkup_result_dispatches__summary 와 같은 칸).

    고치지 않고 바뀔 때마다 줄을 더한다. 화면의 확정 소견은 가장 최근 HUMAN_CONFIRMED 줄이다.
    확정해도 검사 결과 값은 바꾸지 않는다 (2026-12-17 결정, 기존은 CH673 에 덮어씀).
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
        description="확정한 사람. AI 소견과 병원 원래 소견이면 비어 있다",
    )
    account_id: int | None
    status = fields.CharEnumField(
        SummaryKind, max_length=20, null=True, db_index=True, description="소견 구분"
    )

    class Meta:
        table = "checkup_result_summaries"


class CheckupResultEvaluation(Model, BaseMixin):
    """유소견 판정 결과 (기존 checkup_result_dispatches__evaluations 와 같은 칸).

    AI 판정 콜백이 올 때마다 그 결과의 줄을 모두 지우고 새로 넣는다 (기존과 같음).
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
    origin_value = fields.TextField(null=True, description="검진결과 값")
    ai_ref_value = fields.TextField(null=True, description="판정 참고치")
    ai_ref_unit = fields.CharField(max_length=255, null=True, description="판정 참고치 단위")
    # AI 가 보낸 값을 그대로 둔다. 모르는 값도 받으려고 enum 칸을 쓰지 않는다 (기존과 같음).
    fail_reason = fields.CharField(
        max_length=50, null=True, description="AI 판정 실패 사유. ai_unresolved, out_of_range 등"
    )

    class Meta:
        table = "checkup_result_evaluations"


class CheckupResultEvaluationSendSchedule(Model, BaseMixin):
    """유소견 안내 발송 예약 (기존 checkup_result_dispatches__evaluation_send_schedules 와 같은 칸).

    한 줄이 발송 시도 한 번이다. 줄은 RESERVED 에서 한 번만 바뀌고 덮어쓰지 않는다. 날짜를 바꾸면
    옛 줄을 CANCEL 로 닫고 새 줄을 만든다. 그래서 쌓인 줄이 곧 이력이고, 검사항목마다 가장 나중
    줄이 지금 상태다 (기존과 같음).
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

    class Meta:
        table = "checkup_result_evaluation_send_schedules"
        # 발송할 예약 찾기, 결과 한 건의 검사항목별 줄 찾기 (기존과 같음)
        indexes = (("status", "send_date"), ("dispatch_id", "small_checkup_id"))


class CheckupResultMemo(Model, BaseMixin):
    """검진 결과 메모 (기존 checkup_result_dispatch__memo 와 같은 칸).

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
    """종합소견·발송·유소견 상태 이력 (기존 checkup_result_dispatch_state_logs).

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
        description="바꾼 상태. SUMMARY 소견, SEND 발송, EVALUATION 유소견",
    )
    # 세 enum 가운데 하나라 문자열로 둔다. state_type 이 SUMMARY 면 SummaryState, SEND 면 SendState,
    # EVALUATION 이면 EvaluationState.
    # 길이는 summary_state 와 같은 30 이다.
    state = fields.CharField(max_length=30, description="바뀐 뒤 상태")
    send_date = fields.DateField(null=True, description="발송 예약할 때 고른 날짜")

    class Meta:
        table = "checkup_result_dispatch_state_logs"
