from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from app.core.schemas import Schema
from app.enums.checkup_results import EvaluationState


@dataclass(frozen=True)
class AiSummaryRequestData:
    """AI 서버에 보낼 검진 결과 하나. 등록이면 큐 등록, 수정·덮어쓰기면 큐 재등록이다."""

    checkup_result_id: int
    is_update: bool
    # 유소견을 확정하기 전에 검사값이 바뀌었는지. 보내는 사이에 확정되면 확정 후 결과 변경을 켠다
    is_changed_before_confirm: bool = False


class AiEvaluationRegenerateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    evaluation_state: EvaluationState = Field(description="바뀐 유소견 상태 (분류중)")


# 유소견 판정 콜백. 모르는 칸은 무시한다 (ADR 0022).
# 판정 등급은 숫자 1 낮음, 2 중간, 3 높음이다.
LegacyEvaluationLevel = Literal[1, 2, 3]
# 검진 결과 키 길이. 검진 결과 키는 UUID 다
_RESULT_KEY_MAX_LENGTH = 36


class AiEvaluationItem(BaseModel):
    """판정한 항목 하나."""

    small_checkup_code: str = Field(description="소검사 코드")
    level: LegacyEvaluationLevel | None = Field(
        default=None, description="판정 등급 1 낮음, 2 중간, 3 높음. null 이면 AI 가 판정하지 못함"
    )
    origin_value: str = Field(description="검진결과 값")
    ai_ref_value: str | None = Field(default=None, description="판정 참고치")
    ai_ref_unit: str | None = Field(default=None, description="판정 참고치 단위")


class AiEvaluationCallbackItem(AiEvaluationItem):
    """콜백으로 받는 항목. 실패 사유는 받기만 하고 응답에는 넣지 않는다."""

    fail_reason: str | None = Field(
        default=None,
        description="level 이 null 일 때의 실패 사유. 비어 오면 ai_unresolved, 모르는 값도 저장",
    )


class AiEvaluationSuccessRequest(BaseModel):
    result_key: str = Field(max_length=_RESULT_KEY_MAX_LENGTH, description="검진결과 Key")
    transaction_id: str | None = Field(
        default=None, description="요청 번호. 없으면 최신 요청인지 확인하지 않는다"
    )
    evaluations: list[AiEvaluationCallbackItem] = Field(description="판정결과")


class AiEvaluationFailureRequest(BaseModel):
    result_key: str = Field(max_length=_RESULT_KEY_MAX_LENGTH, description="검진결과 Key")
    transaction_id: str | None = Field(
        default=None, description="요청 번호. 없으면 최신 요청인지 확인하지 않는다"
    )
    error_message: str | None = Field(default=None, description="오류 메시지. 저장하지 않는다")


class AiEvaluationCallbackResponse(BaseModel):
    """AI 서버가 받는 콜백 응답 (ADR 0022). envelope 없이 snake_case 로 준다."""

    result_key: str = Field(description="결과키")
    state: int = Field(
        description="유소견 상태 (숫자). 1 결과등록, 2 분류중, 3 분류 성공, 4 분류실패, "
        "5 검토 확정, 6 발송 중, 7 모두 발송"
    )
    evaluations: list[AiEvaluationItem] | None = Field(default=None, description="판정결과")
