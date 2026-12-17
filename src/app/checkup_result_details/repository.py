from app.db.models import CheckupResultDetail, CheckupResultDispatch, CheckupResultSummary
from app.enums.checkup_results import SummaryKind


class CheckupResultDetailRepository:
    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """진행 상태 한 줄과 결과·센터·작성자를 함께 가져온다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result__center", "account")

    async def find_details(self, checkup_result_id: int) -> list[CheckupResultDetail]:
        """결과 값을 저장한 순서로. 소분류·대분류·중분류·해석 기준을 함께 가져온다."""
        return (
            await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
            .select_related(
                "small_checkup__large_checkup",
                "small_checkup__middle_checkup",
                "small_checkup_criteria",
            )
            .order_by("id")
        )

    async def find_latest_summary(self, dispatch_id: int) -> CheckupResultSummary | None:
        """가장 최근의 종합소견(AI 소견 또는 확정 소견). 병원 원래 소견은 넣지 않는다.

        병원 소견은 종합소견의 재료라 따로 준다 (2026-12-18 결정, 기존 화면과 같음).
        """
        return (
            await CheckupResultSummary.filter(dispatch_id=dispatch_id)
            .exclude(status=SummaryKind.HUMAN_PRIMARY)
            .order_by("-id")
            .first()
        )

    async def find_latest_hospital_summary(self, dispatch_id: int) -> CheckupResultSummary | None:
        """가장 최근의 병원 원래 소견. 지운 것도 빈 글 한 줄로 쌓여 있다."""
        return (
            await CheckupResultSummary.filter(
                dispatch_id=dispatch_id, status=SummaryKind.HUMAN_PRIMARY
            )
            .order_by("-id")
            .first()
        )
