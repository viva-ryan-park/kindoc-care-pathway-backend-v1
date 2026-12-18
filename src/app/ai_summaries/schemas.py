from dataclasses import dataclass

from pydantic import Field

from app.core.schemas import RequestSchema, Schema
from app.enums.checkup_results import SummaryState


@dataclass(frozen=True)
class AiSummaryRequestData:
    """AI 서버에 보낼 검진 결과 하나. 등록이면 큐 등록, 수정·덮어쓰기면 큐 재등록이다."""

    checkup_result_id: int
    is_update: bool


class AiSummaryCallbackRequest(RequestSchema):
    """AI 서버가 보내는 소견 (기존 콜백 본문과 같음)."""

    summary: str = Field(description="AI 가 만든 종합소견. 비어 있으면 소견생성실패로 본다")


class AiSummaryCallbackResponse(Schema):
    result_key: str = Field(description="검진 결과 키")
    summary_state: SummaryState = Field(description="바뀐 종합소견 상태")


class AiSummaryRegenerateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    summary_state: SummaryState = Field(description="바뀐 종합소견 상태 (소견생성중)")
