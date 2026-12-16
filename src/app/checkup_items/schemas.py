from pydantic import Field

from app.core.schemas import Schema


class MiddleCheckupTreeItem(Schema):
    id: int = Field(description="중분류 번호")
    code: str = Field(description="중분류 코드 (EX 뒤에 숫자)")
    name: str = Field(description="중분류 이름")


class LargeCheckupTreeItem(Schema):
    """분류 나무의 대분류 하나와 그 아래 중분류."""

    id: int = Field(description="대분류 번호")
    code: str = Field(description="대분류 코드 (CA 뒤에 숫자)")
    name: str = Field(description="대분류 이름")
    middle_checkups: list[MiddleCheckupTreeItem] = Field(
        description="하위 중분류. 코드 뒤 숫자 순서. 없으면 빈 목록"
    )
