from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from app.core.schemas import Schema
from app.enums.checkup_results import EvaluationState, SummaryState


@dataclass(frozen=True)
class AiSummaryRequestData:
    """AI 서버에 보낼 검진 결과 하나. 등록이면 큐 등록, 수정·덮어쓰기면 큐 재등록이다."""

    checkup_result_id: int
    is_update: bool


class AiSummaryCallbackRequest(BaseModel):
    """AI 서버가 보내는 소견. 기존 콜백 본문과 같고 모르는 칸은 무시한다 (ADR 0022)."""

    summary: str = Field(description="AI 가 만든 종합소견. 비어 있으면 소견생성실패로 본다")


class AiSummaryCallbackResponse(BaseModel):
    """기존 콜백 응답과 같은 모양 (ADR 0022). envelope 없이 snake_case 로 준다."""

    result_key: str = Field(description="결과키")
    state: int = Field(
        description="진행 상태 (기존 숫자). 1 등록완료, 2 발송대기, 3 발송완료, 4 발송실패, "
        "5 발송취소, 6 AI 소견생성 성공, 7 AI 소견생성 실패, 8 소견 확정, 9 AI 소견생성 중"
    )
    summary: str | None = Field(default=None, description="이번 콜백으로 저장한 소견. 없으면 null")


class AiEvaluationRegenerateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    evaluation_state: EvaluationState = Field(description="바뀐 유소견 상태 (분류중)")


class AiSummaryRegenerateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    summary_state: SummaryState = Field(description="바뀐 종합소견 상태 (소견생성중)")


# 유소견 판정 콜백. 기존 본문·응답과 같고 모르는 칸은 무시한다 (ADR 0022, 2026-12-18 결정).
# 판정 등급은 기존 숫자 1 낮음, 2 중간, 3 높음이다.
LegacyEvaluationLevel = Literal[1, 2, 3]
# 검진 결과 키 길이. 기존은 24자 ObjectId 형식을 검사했고 Pathway 는 UUID 다 (2026-12-18 결정)
_RESULT_KEY_MAX_LENGTH = 36


class AiEvaluationItem(BaseModel):
    """판정한 항목 하나 (기존 EvaluationDTO 와 같은 칸)."""

    small_checkup_code: str = Field(description="소검사 코드")
    level: LegacyEvaluationLevel | None = Field(
        default=None, description="판정 등급 1 낮음, 2 중간, 3 높음. null 이면 AI 가 판정하지 못함"
    )
    origin_value: str = Field(description="검진결과 값")
    ai_ref_value: str | None = Field(default=None, description="판정 참고치")
    ai_ref_unit: str | None = Field(default=None, description="판정 참고치 단위")


class AiEvaluationCallbackItem(AiEvaluationItem):
    """콜백으로 받는 항목. 실패 사유는 받기만 하고 응답에는 넣지 않는다 (기존과 같음)."""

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
    """기존 콜백 응답과 같은 모양 (ADR 0022). envelope 없이 snake_case 로 준다."""

    result_key: str = Field(description="결과키")
    state: int = Field(
        description="유소견 상태 (기존 숫자). 1 결과등록, 2 분류중, 3 분류 성공, 4 분류실패, "
        "5 검토 확정, 6 발송 중, 7 모두 발송"
    )
    evaluations: list[AiEvaluationItem] | None = Field(default=None, description="판정결과")
