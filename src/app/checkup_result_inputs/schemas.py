from pydantic import Field

from app.core.schemas import RequestSchema, Schema


class ResultInputCheckupQuery(RequestSchema):
    search: str | None = Field(
        default=None,
        description="중분류·소분류 이름·코드, 소분류 설명에 든 글자 (코드는 대소문자 무관)",
    )


class ResultInputSmallCheckup(Schema):
    code: str = Field(description="소분류 코드")
    name: str = Field(description="소분류 이름")
    unit: str = Field(description="단위")
    sub_title: str = Field(description="설명. 없으면 빈 문자열")


class ResultInputCheckupGroup(Schema):
    """중분류 하나와 그 안의 결과 입력용 소분류."""

    middle_checkup_code: str = Field(description="중분류 코드")
    middle_checkup_name: str = Field(description="중분류 이름")
    small_checkups: list[ResultInputSmallCheckup] = Field(description="소분류. 번호 순서")
