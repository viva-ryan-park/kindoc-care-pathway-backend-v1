from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import EvaluationLevel


class LargeCheckup(Model, BaseMixin):
    """검사 대분류.

    회원 앱에서만 쓰던 칸(is_filter, sort)은 두지 않는다. 목록은 코드 뒤 숫자 순서다.
    """

    code = fields.CharField(max_length=10, unique=True, description="대분류 코드 (CA 뒤에 숫자)")
    name = fields.CharField(max_length=30, description="대분류 이름")

    class Meta:
        table = "large_checkups"


class MiddleCheckup(Model, BaseMixin):
    """검사 중분류.

    회원 앱에서만 쓰던 칸(아이콘, 예상 비용, is_filter, is_diff_major)은 두지 않는다.
    """

    code = fields.CharField(max_length=10, unique=True, description="중분류 코드 (EX 뒤에 숫자)")
    name = fields.CharField(max_length=30, description="중분류 이름")
    large_checkup: fields.ForeignKeyRelation[LargeCheckup] = fields.ForeignKeyField(
        "models.LargeCheckup",
        related_name="middle_checkups",
        on_delete=fields.RESTRICT,
        description="상위 대분류",
    )
    large_checkup_id: int

    class Meta:
        table = "middle_checkups"


class BodyPart(Model, BaseMixin):
    """검사의 신체 부위. 유소견 보고서에서 부위별로 검사를 센다.

    화면에서 만들거나 고치지 않는다. 마이그레이션으로만 넣는다.
    """

    code = fields.CharField(max_length=30, unique=True, description="부위 코드 (예: thyroid)")
    name = fields.CharField(max_length=30, description="화면에 보이는 부위 이름")
    sort_order = fields.IntField(default=0, description="화면에 보이는 순서")

    class Meta:
        table = "body_parts"


class SmallCheckup(Model, BaseMixin):
    """검사 소분류 = 검사 항목.

    다른 테이블을 가리키던 reference_info_id, capa_group_id 는 두지 않는다.
    is_evaluation_use 가 참인 항목은 상위 분류 말고는 화면에서 바꿀 수 없다 (해석 기준 포함).
    """

    code = fields.CharField(max_length=10, unique=True, description="검사 코드 (CH 뒤에 숫자)")
    name = fields.CharField(max_length=50, description="검사 이름")
    # 대분류는 중분류에서 알 수 있지만 함께 저장한다. 중분류를 옮기면 같이 바꾼다.
    large_checkup: fields.ForeignKeyRelation[LargeCheckup] = fields.ForeignKeyField(
        "models.LargeCheckup",
        related_name="small_checkups",
        on_delete=fields.RESTRICT,
        description="대분류",
    )
    large_checkup_id: int
    middle_checkup: fields.ForeignKeyRelation[MiddleCheckup] = fields.ForeignKeyField(
        "models.MiddleCheckup",
        related_name="small_checkups",
        on_delete=fields.RESTRICT,
        description="중분류",
    )
    middle_checkup_id: int
    detail = fields.TextField(description="검사 설명. 입력하지 않으면 빈 문자열")
    precaution = fields.TextField(description="주의사항. 입력하지 않으면 빈 문자열")
    method = fields.TextField(description="검사 방법. 입력하지 않으면 빈 문자열")
    unit = fields.CharField(max_length=30, default="", description="측정 단위 (예: mg/dL)")
    is_normal_use = fields.BooleanField(default=True, description="추이 그래프에 정상 범위를 그림")
    is_warning_use = fields.BooleanField(default=True, description="추이 그래프에 주의를 그림")
    is_active = fields.BooleanField(default=True, description="사용 여부")
    is_result_use = fields.BooleanField(
        default=True, description="결과 입력 대상. 거짓이면 검진결과 입력에서 뺀다"
    )
    # 참으로 바꾸는 것은 마이그레이션으로만 한다.
    is_evaluation_use = fields.BooleanField(
        default=False,
        description="유소견 판정에 쓰는 항목. 참이면 상위 분류 말고는 화면에서 바꿀 수 없다",
    )
    method_source = fields.CharField(max_length=200, default="", description="검사 방법 출처")
    national_checkup_key = fields.CharField(
        max_length=50, default="", description="국가검진 항목과 잇는 키"
    )
    extra_info = fields.CharField(max_length=200, default="", description="추가 정보")
    reference = fields.CharField(max_length=200, default="", description="참고 출처")
    reference_url = fields.CharField(max_length=255, default="", description="참고 출처 링크")
    gender = fields.SmallIntField(null=True, description="검사 대상 성별. 1 남, 2 여, 3 공통")
    state = fields.SmallIntField(default=1, description="노출 여부. 0 미노출, 1 노출")
    sub_title = fields.CharField(
        max_length=200, default="", null=True, description="부제목. 검사 목록의 설명"
    )
    wetak_url = fields.CharField(max_length=255, default="", description="위탁검사 안내 링크")
    sample_url = fields.CharField(max_length=255, default="", description="결과지 샘플 링크")
    banner_img_url = fields.CharField(
        max_length=255, default="", null=True, description="배너 이미지 링크"
    )
    text_img_url = fields.CharField(
        max_length=255, default="", null=True, description="배너 안 글자 이미지 링크"
    )
    # 아래 세 값은 AI 서버가 판정할 때 쓴다. 판정 항목의 값은 마이그레이션으로만 넣는다.
    evaluation_name = fields.CharField(
        max_length=50, null=True, description="유소견 판정용 이름. 판정 항목이 아니면 비어 있다"
    )
    evaluation_group = fields.CharField(max_length=255, null=True, description="유소견 묶음 이름")
    # 같은 묶음의 항목은 아래 두 값이 모두 같다. 마이그레이션으로만 넣는다.
    evaluation_group_display_name = fields.CharField(
        max_length=30,
        null=True,
        description="유소견 묶음의 화면 이름. 판정 항목이 아니면 비어 있다",
    )
    evaluation_group_sort_order = fields.IntField(
        null=True, description="유소견 묶음이 화면에 보이는 순서. 판정 항목이 아니면 비어 있다"
    )
    evaluation_sub_group = fields.CharField(
        max_length=50, null=True, description="유소견 판정 중분류. 판정 항목이 아니면 비어 있다"
    )
    # 규칙(.claude/rules/db.md)의 max_length=20 대신 기존 칸 길이 10 을 따른다.
    value_type = fields.CharEnumField(
        SmallCheckupValueType,
        max_length=10,
        default=SmallCheckupValueType.STRING,
        description="결과값 허용 형식. 결과 등록 때 값 형식 검사에 쓴다",
    )
    body_part: fields.ForeignKeyNullableRelation[BodyPart] = fields.ForeignKeyField(
        "models.BodyPart",
        related_name="small_checkups",
        on_delete=fields.RESTRICT,
        null=True,
        description="신체 부위. 정하지 않은 항목은 비어 있다",
    )
    body_part_id: int | None

    class Meta:
        table = "small_checkups"


class SmallCheckupCriteria(Model, BaseMixin):
    """검사 해석 기준.

    기준을 바꿀 때 행을 고치지 않는다. 지금 행의 is_active 를 끄고 새 행을 넣는다.
    그래서 이 테이블이 해석 기준의 이력이다. 소분류마다 is_active 가 참인 행 하나를 쓴다.
    """

    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="criteria",
        on_delete=fields.CASCADE,
        description="소분류",
    )
    small_checkup_id: int
    male_min = fields.FloatField(null=True, description="남성 정상 범위 최소")
    male_max = fields.FloatField(null=True, description="남성 정상 범위 최대")
    female_min = fields.FloatField(null=True, description="여성 정상 범위 최소")
    female_max = fields.FloatField(null=True, description="여성 정상 범위 최대")
    graph_male_min = fields.FloatField(null=True, description="남성 그래프 범위 최소")
    graph_male_max = fields.FloatField(null=True, description="남성 그래프 범위 최대")
    graph_female_min = fields.FloatField(null=True, description="여성 그래프 범위 최소")
    graph_female_max = fields.FloatField(null=True, description="여성 그래프 범위 최대")
    basic_graph_type = fields.IntField(default=0, description="기본 그래프 종류")
    detail_graph_type = fields.IntField(
        default=5,
        description="판정 방식. 1 가운데 정상, 2 이하 정상, 3 이상 정상, 5 그래프 안 씀(정성)",
    )
    is_positive = fields.BooleanField(
        null=True, description="정성 기준. 거짓이면 음성이 정상, 참이면 양성이 정상"
    )
    is_active = fields.BooleanField(default=True, description="지금 쓰는 기준")
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="small_checkup_criterias",
        null=True,
        on_delete=fields.SET_NULL,
        description="기준을 바꾼 관리자. 마이그레이션으로 넣은 행은 비어 있다",
    )
    account_id: int | None
    reason = fields.CharField(
        max_length=255,
        null=True,
        description="기준을 바꾼 사유. 마이그레이션으로 넣은 행은 비어 있다",
    )

    class Meta:
        table = "small_checkup_criterias"
        indexes = (("small_checkup_id", "is_active"),)


class SmallCheckupEvaluationRange(Model, BaseMixin):
    """유소견 판정 범위. 판정 등급마다 한 행이다.

    해석 기준의 정상 범위(보고서 표시, 주의 여부)와 다른 값이다.
    범위는 최소 이상 ~ 최대 미만이고, 빈 쪽은 끝이 없다. 최소·최대가 모두 비면 키워드로만 판정한다.
    한 등급의 범위가 둘이면(낮은 쪽과 높은 쪽) 같은 등급의 행을 둘 넣는다.
    행을 고치지 않는다. 해석 기준처럼 새 해석 기준 행에 새로 넣고, 마이그레이션으로만 바꾼다.
    """

    small_checkup_criteria: fields.ForeignKeyRelation[SmallCheckupCriteria] = (
        fields.ForeignKeyField(
            "models.SmallCheckupCriteria",
            related_name="evaluation_ranges",
            on_delete=fields.CASCADE,
            description="해석 기준",
        )
    )
    small_checkup_criteria_id: int
    evaluation_level = fields.CharEnumField(
        EvaluationLevel,
        max_length=20,
        description="판정 등급. LOW 정상, MEDIUM 경계, HIGH 질환의심",
    )
    evaluation_male_min = fields.FloatField(null=True, description="남성 판정 범위 최소 (이상)")
    evaluation_male_max = fields.FloatField(null=True, description="남성 판정 범위 최대 (미만)")
    evaluation_female_min = fields.FloatField(null=True, description="여성 판정 범위 최소 (이상)")
    evaluation_female_max = fields.FloatField(null=True, description="여성 판정 범위 최대 (미만)")
    evaluation_keywords: list[str] = fields.JSONField(
        default=list, description="이 등급으로 판정하는 글자 목록. 없으면 빈 목록"
    )

    class Meta:
        table = "small_checkup_evaluation_ranges"
