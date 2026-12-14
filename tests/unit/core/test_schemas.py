"""공통 스키마 — JSON 키 camelCase (규약 §4), KstDatetime 안에서는 UTC·JSON 은 KST (규약 §9.1)."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.core.schemas import KstDatetime, RequestSchema, Schema


class _Sample(Schema):
    at: KstDatetime


class _Named(Schema):
    group_name: str


class _NamedRequest(RequestSchema):
    group_name: str


def test_schema_json_keys_are_camel_case() -> None:
    named = _Named(group_name="KMI")

    assert named.model_dump(mode="json") == {"groupName": "KMI"}
    # 파이썬 안에서는 snake_case 이름을 쓴다
    assert named.model_dump(by_alias=False) == {"group_name": "KMI"}


def test_request_schema_camel_case_key_is_accepted() -> None:
    request = _NamedRequest.model_validate({"groupName": "KMI"})

    assert request.group_name == "KMI"


def test_request_schema_snake_case_key_is_rejected() -> None:
    with pytest.raises(ValidationError) as error:
        _NamedRequest.model_validate({"group_name": "KMI"})

    assert {(item["loc"], item["type"]) for item in error.value.errors()} == {
        (("groupName",), "missing"),
        (("group_name",), "extra_forbidden"),
    }


def test_request_schema_by_name_in_code_is_accepted() -> None:
    request = _NamedRequest.model_validate({"group_name": "KMI"}, by_name=True)

    assert request.group_name == "KMI"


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
