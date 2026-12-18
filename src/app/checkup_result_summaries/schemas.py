from dataclasses import dataclass
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import RequestSchema, Schema
from app.enums.checkup_results import SummaryState


class SummaryConfirmRequest(RequestSchema):
    # 앞뒤 공백을 지우고 빈 글이면 400 (2026-12-17 결정, 기존은 빈 글도 받음)
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description="확정할 종합소견. 앞뒤 공백은 지우고, 빈 글이면 400"
    )


class SummaryStateResponse(Schema):
    id: int = Field(description="검진 결과 번호")
    summary_state: SummaryState = Field(description="종합소견 상태")


@dataclass(frozen=True)
class SummaryConfirmData:
    """service → repository 전달용."""

    dispatch_id: int
    summary: str
    account_id: int


@dataclass(frozen=True)
class SummaryCancelData:
    """service → repository 전달용. 발송 상태가 있었으면 clears_send 가 참이다."""

    dispatch_id: int
    summary_state: SummaryState
    clears_send: bool
    account_id: int
