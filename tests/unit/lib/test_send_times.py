"""알림톡을 메시지허브에 넣는 때 단위 테스트."""

from datetime import UTC, date, datetime, time

import pytest

from app.lib.send_times import find_send_attempt, log_months, oldest_send_date
from app.lib.timezones import KST


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (13, 59, False),
        (14, 0, True),
        (14, 9, True),
        # 같은 시각에 두 바퀴 넣지 않는다
        (14, 10, False),
        (15, 0, True),
        (16, 9, True),
        (16, 10, False),
        (17, 0, False),
    ],
)
def test_find_send_attempt_opens_three_times_a_day(hour: int, minute: int, expected: bool) -> None:
    now = datetime(2026, 12, 24, hour, minute, tzinfo=KST).astimezone(UTC)

    attempt = find_send_attempt(now, time(14, 0))

    assert attempt == (datetime(2026, 12, 24, hour, tzinfo=KST) if expected else None)


@pytest.mark.parametrize(
    ("hour", "minute", "expected"),
    [
        (0, 0, date(2026, 12, 22)),
        # 3일째 16시에 넣는 바퀴까지는 기한 안이다
        (16, 9, date(2026, 12, 22)),
        (16, 10, date(2026, 12, 23)),
        (23, 59, date(2026, 12, 23)),
    ],
)
def test_oldest_send_date_closes_after_last_attempt(hour: int, minute: int, expected: date) -> None:
    now = datetime(2026, 12, 24, hour, minute, tzinfo=KST).astimezone(UTC)

    assert oldest_send_date(now, time(14, 0)) == expected


def test_log_months_includes_previous_and_next_month() -> None:
    # 결과가 다음 달 로그 테이블로 갈 수 있어 앞뒤 달을 함께 본다 (해 바뀜 포함)
    assert log_months([date(2026, 12, 31), date(2026, 12, 1)]) == [
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2027, 1, 1),
    ]
