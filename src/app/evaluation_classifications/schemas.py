"""AI 가 낸 판정을 저장할 때 쓰는 값."""

from dataclasses import dataclass

from app.enums.checkup_results import EvaluationLevel

# 판정하지 못한 검사의 실패 사유. 다시 요청하면 풀릴 수 있는 실패다
FAIL_REASON_AI_UNRESOLVED = "ai_unresolved"


@dataclass(frozen=True)
class EvaluationRowData:
    """판정 결과 한 줄로 저장할 값."""

    small_checkup_id: int
    level: EvaluationLevel | None
    ai_level: EvaluationLevel | None
    origin_value: str | None
    ai_ref_value: str | None
    ai_ref_unit: str | None
    fail_reason: str | None
