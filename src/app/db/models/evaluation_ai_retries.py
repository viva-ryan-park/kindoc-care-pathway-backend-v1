from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.checkup_results import CheckupResultDispatch
from app.enums.evaluation_ai_retries import (
    EvaluationAiRetryOutcome,
    EvaluationAiRetryStatus,
    EvaluationAiRetryStopReason,
)


class EvaluationAiRetry(Model, BaseMixin):
    """유소견 AI 요청 하나의 자동 재시도 진행. 줄이 없는 요청은 다시 보내지 않는다."""

    dispatch: fields.ForeignKeyRelation[CheckupResultDispatch] = fields.ForeignKeyField(
        "models.CheckupResultDispatch",
        related_name="evaluation_ai_retries",
        on_delete=fields.CASCADE,
        description="진행 상태 한 줄",
    )
    dispatch_id: int
    # 다시 보낼 때도 같은 번호를 쓴다
    transaction_id = fields.CharField(max_length=64, unique=True, description="AI 요청 번호")
    status = fields.CharEnumField(EvaluationAiRetryStatus, max_length=16, description="단계")
    attempt_count = fields.SmallIntField(
        description="보낸 횟수. 최초 요청이 1. AI 서버가 받지 않은 것도 센다"
    )
    unresolved_count = fields.SmallIntField(
        default=0, description="판정하지 못한 검사가 남은 응답 수. 검사가 여러 개여도 응답마다 1"
    )
    deadline_at = fields.DatetimeField(description="최초 요청에서 48시간 뒤. 바꾸지 않는다")
    next_action_at = fields.DatetimeField(
        null=True,
        description="READY 는 다음 요청 시각, WAITING 은 종료를 점검할 시각. 끝나면 비운다",
    )
    last_outcome = fields.CharEnumField(
        EvaluationAiRetryOutcome, max_length=24, null=True, description="마지막 응답의 결과"
    )
    stop_reason = fields.CharEnumField(
        EvaluationAiRetryStopReason, max_length=24, null=True, description="끝낸 까닭"
    )

    class Meta:
        table = "evaluation_ai_retries"
        # 시각이 된 줄 찾기
        indexes = (("status", "next_action_at"),)
