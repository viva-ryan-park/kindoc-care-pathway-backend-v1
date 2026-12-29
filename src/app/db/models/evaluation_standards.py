from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.db.models.checkup_centers import CheckupCenter
from app.db.models.checkup_items import SmallCheckup
from app.enums.checkup_results import EvaluationLevel


class EvaluationDefaultTextVersion(Model, BaseMixin):
    """유소견 기본 안내 문구 전체의 버전.

    문구를 바꿀 때 있는 버전을 고치지 않는다. 새 버전과 그 버전의 문구를 모두 새로 넣는다.
    확정한 안내가 어느 문구에서 나왔는지 남기기 위해서다. 마이그레이션으로만 넣는다.
    """

    version = fields.IntField(unique=True, description="버전 번호")
    published_at = fields.DatetimeField(
        null=True, description="쓰기 시작한 시각. 비어 있으면 아직 쓰지 않는다"
    )
    description = fields.CharField(max_length=255, null=True, description="버전 설명")

    class Meta:
        table = "evaluation_default_text_versions"


class EvaluationDefaultText(Model, BaseMixin):
    """유소견 기본 안내 문구. 검사 전용 문구가 없으면 그 등급의 공통 문구를 쓴다."""

    version: fields.ForeignKeyRelation[EvaluationDefaultTextVersion] = fields.ForeignKeyField(
        "models.EvaluationDefaultTextVersion",
        related_name="default_texts",
        on_delete=fields.RESTRICT,
        description="문구 버전",
    )
    version_id: int
    # MySQL 의 고유 제약은 빈 값끼리 겹치는 것을 막지 않는다. 공통 문구는 등급마다 한 줄만 넣는다.
    small_checkup: fields.ForeignKeyNullableRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="evaluation_default_texts",
        null=True,
        on_delete=fields.RESTRICT,
        description="검사항목(소분류). 비어 있으면 공통 문구",
    )
    small_checkup_id: int | None
    level = fields.CharEnumField(EvaluationLevel, max_length=10, description="판정 등급")
    text = fields.TextField(description="안내 문구")

    class Meta:
        table = "evaluation_default_texts"
        unique_together = (("version_id", "small_checkup_id", "level"),)


class EvaluationCycle(Model, BaseMixin):
    """유소견 추적 주기. 검사항목과 판정 등급마다 한 줄이다. 마이그레이션으로만 넣는다."""

    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="evaluation_cycles",
        on_delete=fields.RESTRICT,
        description="검사항목(소분류)",
    )
    small_checkup_id: int
    level = fields.CharEnumField(EvaluationLevel, max_length=10, description="판정 등급")
    cycle_months = fields.SmallIntField(
        description="검진일부터 다시 검사할 때까지의 개월 수. 0 은 즉시"
    )
    lead_days = fields.SmallIntField(description="다시 검사할 날보다 먼저 안내를 보내는 일수")

    class Meta:
        table = "evaluation_cycles"
        unique_together = (("small_checkup_id", "level"),)


class EvaluationCenterDefaultText(Model, BaseMixin):
    """병원이 저장한 유소견 기본 안내 문구의 이력.

    더하기만 하고 고치지 않는다. 센터·검사항목·판정 등급마다 가장 나중 줄이 지금 문구다.
    """

    center: fields.ForeignKeyRelation[CheckupCenter] = fields.ForeignKeyField(
        "models.CheckupCenter",
        related_name="evaluation_center_default_texts",
        on_delete=fields.RESTRICT,
        description="문구를 저장한 검진센터",
    )
    center_id: int
    small_checkup: fields.ForeignKeyRelation[SmallCheckup] = fields.ForeignKeyField(
        "models.SmallCheckup",
        related_name="evaluation_center_default_texts",
        on_delete=fields.RESTRICT,
        description="검사항목(소분류)",
    )
    small_checkup_id: int
    level = fields.CharEnumField(EvaluationLevel, max_length=10, description="판정 등급")
    text = fields.TextField(
        null=True, description="안내 문구. 비어 있으면 병원 기본 문구를 해제한 것이다"
    )
    created_by: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="evaluation_center_default_texts",
        null=True,
        on_delete=fields.SET_NULL,
        description="저장한 사람",
    )
    created_by_id: int | None
    request_id = fields.CharField(
        max_length=36, description="요청 번호. 같은 요청에서 생긴 변경 이벤트와 같다"
    )

    class Meta:
        table = "evaluation_center_default_texts"
        # 지금 문구 찾기
        indexes = (("center_id", "small_checkup_id", "level", "id"),)
