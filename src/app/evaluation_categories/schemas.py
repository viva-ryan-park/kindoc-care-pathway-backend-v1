from pydantic import Field

from app.core.schemas import Schema


class EvaluationCategoryResponse(Schema):
    """유소견 카테고리 하나. 소분류의 유소견 묶음이다."""

    name: str = Field(description="유소견 묶음 이름. 목록을 카테고리로 거를 때 쓴다")
    display_name: str = Field(description="화면에 보이는 이름")
