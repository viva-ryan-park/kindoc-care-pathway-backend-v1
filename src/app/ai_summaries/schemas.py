from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.core.schemas import Schema
from app.enums.checkup_results import SummaryState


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


class AiSummaryRegenerateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    summary_state: SummaryState = Field(description="바뀐 종합소견 상태 (소견생성중)")
