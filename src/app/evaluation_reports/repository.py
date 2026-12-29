from app.db.models import (
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultSummary,
    SmallCheckupCriteria,
)
from app.enums.checkup_results import SummaryKind


class EvaluationReportRepository:
    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """보고서 한 건의 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result__center")

    async def find_latest_hospital_summary(self, dispatch_id: int) -> CheckupResultSummary | None:
        """가장 최근의 병원 종합소견. 지운 것도 빈 글 한 줄로 쌓여 있다."""
        return (
            await CheckupResultSummary.filter(
                dispatch_id=dispatch_id, status=SummaryKind.HUMAN_PRIMARY
            )
            .order_by("-id")
            .first()
        )

    async def find_judged_evaluations(self, dispatch_id: int) -> list[CheckupResultEvaluation]:
        """AI 가 판정한 항목을 판정한 순서로. 소분류와 대분류를 함께 읽는다."""
        return (
            await CheckupResultEvaluation.filter(dispatch_id=dispatch_id, level__isnull=False)
            .select_related("small_checkup__large_checkup")
            .order_by("id")
        )

    async def find_active_basic_graph_types(self, small_checkup_ids: list[int]) -> dict[int, int]:
        """소분류 번호 → 지금 쓰는 해석 기준의 결과 표시 유형. 기준이 없는 소분류는 빠진다."""
        if not small_checkup_ids:
            return {}
        return dict(
            await SmallCheckupCriteria.filter(
                small_checkup_id__in=small_checkup_ids, is_active=True
            ).values_list("small_checkup_id", "basic_graph_type")
        )
