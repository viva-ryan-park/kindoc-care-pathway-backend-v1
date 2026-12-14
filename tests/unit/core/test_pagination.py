"""to_page_response — 모델 페이지를 응답 스키마 페이지로 바꾼다."""

from fastapi_pagination import Page
from pydantic import Field
from pytest_mock import MockerFixture

from app.core.pagination import to_page_response
from app.core.schemas import Schema
from app.db.models import CenterGroup


class _SameNameItem(Schema):
    id: int = Field(description="번호")
    group_name: str = Field(description="이름")


class _RenamedItem(Schema):
    id: int = Field(description="번호")
    name: str = Field(description="이름")


def _page(mocker: MockerFixture) -> Page[CenterGroup]:
    group = mocker.Mock(spec=CenterGroup, id=1, group_name="KMI")
    return Page[CenterGroup](items=[group], page=2, size=10, total=1, pages=3)


def _to_renamed_item(group: CenterGroup) -> _RenamedItem:
    return _RenamedItem(id=group.id, name=group.group_name)


def test_to_page_response_model_validate_converts_same_name_fields(
    mocker: MockerFixture,
) -> None:
    page = _page(mocker)

    result = to_page_response(page, _SameNameItem.model_validate)

    assert result.model_dump(by_alias=False) == {
        "items": [{"id": 1, "group_name": "KMI"}],
        "page_data": {"page": 2, "pages": 3, "size": 10, "total": 1},
    }


def test_to_page_response_convert_function_converts_renamed_fields(
    mocker: MockerFixture,
) -> None:
    page = _page(mocker)

    result = to_page_response(page, _to_renamed_item)

    assert result.model_dump(by_alias=False) == {
        "items": [{"id": 1, "name": "KMI"}],
        "page_data": {"page": 2, "pages": 3, "size": 10, "total": 1},
    }
