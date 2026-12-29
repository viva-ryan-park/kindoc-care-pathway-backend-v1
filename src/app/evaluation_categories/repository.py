from app.db.models import SmallCheckup


class EvaluationCategoryRepository:
    async def find_categories(self) -> list[tuple[str, str]]:
        """판정 항목의 유소견 묶음 (이름, 화면 이름). 화면에 보이는 순서."""
        rows = (
            await SmallCheckup.filter(is_evaluation_use=True)
            .distinct()
            .order_by("evaluation_group_sort_order")
            .values_list(
                "evaluation_group", "evaluation_group_display_name", "evaluation_group_sort_order"
            )
        )
        return [(name, display_name) for name, display_name, _ in rows]
