from app.core.exceptions import BadRequestError


class EvaluationCategoryNotFoundError(BadRequestError):
    """details 에 없는 카테고리 이름을 담는다."""

    code = "EVALUATION_CATEGORY_NOT_FOUND"
    message = "없는 유소견 카테고리입니다."
