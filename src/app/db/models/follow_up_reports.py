from typing import Any

from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.checkup_results import CheckupResult


class SentFollowUpReport(Model, BaseMixin):
    """발송에 성공한 시점의 추적관찰 보고서 한 벌. 수검자에게는 가장 최근 행을 보여 준다.

    발송에 성공할 때마다 한 행을 더하고, 저장한 행은 고치지 않는다. 검진 결과나 검사 항목을
    나중에 고쳐도 수검자가 받은 내용은 그대로 남는다.
    """

    checkup_result: fields.ForeignKeyRelation[CheckupResult] = fields.ForeignKeyField(
        "models.CheckupResult",
        related_name="sent_follow_up_reports",
        on_delete=fields.CASCADE,
        description="검진 결과",
    )
    checkup_result_id: int
    report: dict[str, Any] = fields.JSONField(
        description="보고서 한 벌. 추적관찰 보고서 조회 응답과 같은 내용이고 이름은 가린 값이다"
    )
    sent_at = fields.DatetimeField(description="발송에 성공한 시각")

    class Meta:
        table = "sent_follow_up_reports"
