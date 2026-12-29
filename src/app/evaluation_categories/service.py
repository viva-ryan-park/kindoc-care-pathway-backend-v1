from app.evaluation_categories.repository import EvaluationCategoryRepository
from app.evaluation_categories.schemas import EvaluationCategoryResponse


class EvaluationCategoryService:
    """유소견 카테고리."""

    def __init__(self, repository: EvaluationCategoryRepository) -> None:
        self.repository = repository

    async def list_categories(self) -> list[EvaluationCategoryResponse]:
        """화면에 보이는 순서의 유소견 카테고리. 병원과 관계없이 같다."""
        return [
            EvaluationCategoryResponse(name=name, display_name=display_name)
            for name, display_name in await self.repository.find_categories()
        ]
