"""시간대 변환. 저장은 UTC, 사람에게 보여 줄 때는 KST (규약 §9.1)."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def to_kst(value: datetime) -> datetime:
    """시간대가 있는 시각을 KST 로 바꾼다."""
    return value.astimezone(KST)


def kst_day_range(day: date) -> tuple[datetime, datetime]:
    """KST 기준 하루를 UTC 범위 [시작, 끝) 로 바꾼다. "오늘 생성된 것" 같은 조회에 쓴다."""
    start = datetime.combine(day, time.min, KST).astimezone(UTC)
    return start, start + timedelta(days=1)
