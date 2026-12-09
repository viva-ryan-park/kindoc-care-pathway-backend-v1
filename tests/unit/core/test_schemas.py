"""KstDatetime — 안에서는 UTC, JSON 으로 나갈 때만 KST (규약 §9.1)."""

from datetime import UTC, datetime

from app.core.schemas import KstDatetime, Schema


class _Sample(Schema):
    at: KstDatetime


def test_kst_datetime_naive_input_is_treated_as_kst() -> None:
    sample = _Sample.model_validate({"at": "2026-10-27T15:00:00"})

    assert sample.at == datetime(2026, 10, 27, 6, 0, tzinfo=UTC)


def test_kst_datetime_offset_input_is_converted_to_utc() -> None:
    sample = _Sample.model_validate({"at": "2026-10-27T06:00:00Z"})

    assert sample.at == datetime(2026, 10, 27, 6, 0, tzinfo=UTC)
    assert sample.at.tzinfo == UTC


def test_kst_datetime_json_output_is_kst_with_offset_in_seconds() -> None:
    sample = _Sample(at=datetime(2026, 10, 27, 6, 0, 0, 123456, tzinfo=UTC))

    assert sample.model_dump(mode="json") == {"at": "2026-10-27T15:00:00+09:00"}
    # 파이썬 안에서는 변환하지 않는다
    assert sample.model_dump()["at"].tzinfo == UTC
