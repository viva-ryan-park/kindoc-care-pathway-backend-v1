from datetime import UTC, date, datetime

from app.lib.timezones import KST, kst_day_range, to_kst


def test_to_kst_utc_time_adds_nine_hours() -> None:
    converted = to_kst(datetime(2026, 10, 27, 6, 0, tzinfo=UTC))

    assert converted.tzinfo == KST
    assert (converted.day, converted.hour) == (27, 15)


def test_kst_day_range_returns_utc_half_open_range() -> None:
    start, end = kst_day_range(date(2026, 10, 27))

    # KST 10/27 00:00 = UTC 10/26 15:00
    assert start == datetime(2026, 10, 26, 15, 0, tzinfo=UTC)
    assert end == datetime(2026, 10, 27, 15, 0, tzinfo=UTC)
