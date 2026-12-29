"""유소견 AI 자동 재시도의 값."""

from enum import StrEnum


class EvaluationAiRetryStatus(StrEnum):
    """자동 재시도의 단계."""

    # 다음 요청 시각을 기다림
    READY = "READY"
    # 요청을 보내는 중이거나 응답을 기다림
    WAITING = "WAITING"
    # 끝남
    DONE = "DONE"


class EvaluationAiRetryOutcome(StrEnum):
    """AI 응답 한 번의 결과. 유소견 판정 대상 검사만 본다."""

    # 모두 판정함
    SUCCESS = "SUCCESS"
    # 판정하지 못한 검사가 있음. 다시 요청하면 풀릴 수 있다
    AI_UNRESOLVED = "AI_UNRESOLVED"
    # 판정 범위를 벗어나 판정하지 못한 검사만 있음. 다시 요청해도 같다
    OUT_OF_RANGE = "OUT_OF_RANGE"
    # 처리 실패, 또는 AI 서버가 요청을 받지 않음
    PROCESSING_FAILED = "PROCESSING_FAILED"


class EvaluationAiRetryStopReason(StrEnum):
    """자동 재시도를 끝낸 까닭."""

    # 다시 요청할 검사가 없음
    COMPLETED = "COMPLETED"
    # 정한 횟수를 다 씀
    LIMIT = "LIMIT"
    # 최초 요청에서 48시간이 지남
    DEADLINE = "DEADLINE"
    # 새 요청이 나갔거나 다른 경로로 분류가 끝남
    SUPERSEDED = "SUPERSEDED"
    # 재시도 설정을 끔
    DISABLED = "DISABLED"
