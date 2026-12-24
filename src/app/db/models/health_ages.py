from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.checkup_results import CheckupResult
from app.enums.health_ages import HealthAgeOrgan


class CheckupResultHealthAge(Model, BaseMixin):
    """검진 결과의 부위별 건강나이. AI 서버가 지금 저장된 검사값으로 계산한 값이다.

    받지 못한 부위는 행이 없다. 검사값이 바뀌면 그 결과의 행을 모두 지우고 다시 받는다.
    """

    checkup_result: fields.ForeignKeyRelation[CheckupResult] = fields.ForeignKeyField(
        "models.CheckupResult",
        related_name="health_ages",
        on_delete=fields.CASCADE,
        description="검진 결과",
    )
    checkup_result_id: int
    organ = fields.CharEnumField(HealthAgeOrgan, max_length=20, description="부위")
    health_age = fields.FloatField(description="건강나이 (세)")
    peer_rank = fields.IntField(
        null=True, description="또래 순위. 상위 몇 %인지 1~100. 순위표가 없으면 null"
    )
    best_age_difference = fields.IntField(
        null=True,
        description="또래 1위의 건강나이에서 실제 나이를 뺀 값 (세). 순위표가 없으면 null",
    )

    class Meta:
        table = "checkup_result_health_ages"
        unique_together = (("checkup_result", "organ"),)
