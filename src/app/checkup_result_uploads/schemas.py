from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from app.core.schemas import Schema


@dataclass(frozen=True)
class BulkTemplateColumn:
    """일괄 등록 양식의 결과 값 칸 하나. 1행 이름, 2행 단위, 3행 코드."""

    code: str
    name: str
    unit: str


BulkUploadRowStatus = Literal["CREATED", "UPDATED", "FAILED"]


class CheckupResultBulkUploadRow(Schema):
    """엑셀 한 줄의 처리 결과. 개인정보는 넣지 않는다."""

    row: int = Field(description="엑셀 줄 번호")
    status: BulkUploadRowStatus = Field(
        description="CREATED 새로 등록, UPDATED 덮어씀, FAILED 실패"
    )
    reason: str | None = Field(default=None, description="실패 사유 코드. 실패일 때만")
    small_checkup_codes: list[str] | None = Field(
        default=None, description="실패 사유와 관련된 소분류 코드. 있을 때만"
    )


class CheckupResultBulkUploadResponse(Schema):
    success_count: int = Field(description="등록하거나 덮어쓴 줄 수")
    failed_count: int = Field(description="실패한 줄 수")
    rows: list[CheckupResultBulkUploadRow] = Field(description="줄별 결과. 빈 줄은 빠진다")


@dataclass(frozen=True)
class BulkSavedResult:
    """저장한 검진 결과 하나. 응답한 뒤 AI 서버에 보낼 때 쓴다."""

    checkup_result_id: int
    is_created: bool
    # 유소견을 확정하기 전에 검사값이 바뀌었는지
    is_changed_before_confirm: bool = False


@dataclass(frozen=True)
class BulkUploadResult:
    """service → router 전달용. 응답과, 응답한 뒤 AI 서버에 보낼 검진 결과들."""

    response: CheckupResultBulkUploadResponse
    saved_results: list[BulkSavedResult]
