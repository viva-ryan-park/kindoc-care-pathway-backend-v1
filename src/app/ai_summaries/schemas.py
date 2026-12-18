from dataclasses import dataclass


@dataclass(frozen=True)
class AiSummaryRequestData:
    """AI 서버에 보낼 검진 결과 하나. 등록이면 큐 등록, 수정·덮어쓰기면 큐 재등록이다."""

    checkup_result_id: int
    is_update: bool
