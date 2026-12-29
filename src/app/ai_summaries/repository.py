from datetime import datetime

from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    SmallCheckup,
    SmallCheckupEvaluationRange,
)


class AiSummaryRepository:
    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """진행 상태 한 줄과 검진 결과·센터를 함께 가져온다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result__center")

    async def get_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch:
        """있는 줄을 다시 읽는다. AI 서버에 보낼 본문을 만들 때 쓴다."""
        return await CheckupResultDispatch.get(checkup_result_id=checkup_result_id).select_related(
            "checkup_result__center"
        )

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

    async def find_evaluation_ranges(
        self, criteria_ids: set[int]
    ) -> list[SmallCheckupEvaluationRange]:
        """해석 기준들에 딸린 유소견 판정 범위. 넣은 순서."""
        return await SmallCheckupEvaluationRange.filter(
            small_checkup_criteria_id__in=criteria_ids
        ).order_by("id")

    async def get_dispatch_for_update(self, dispatch_id: int) -> CheckupResultDispatch:
        """상태를 바꾸기 전에 진행 상태 한 줄을 잠그고 읽는다. 트랜잭션 안에서 부른다."""
        return await CheckupResultDispatch.select_for_update().get(id=dispatch_id)

    async def find_dispatch_by_result_key_for_update(
        self, result_key: str
    ) -> CheckupResultDispatch | None:
        """콜백을 받을 때 진행 상태 한 줄을 잠그고 읽는다. 트랜잭션 안에서 부른다."""
        return await CheckupResultDispatch.select_for_update().get_or_none(
            checkup_result__result_key=result_key
        )

    async def update_evaluation_transaction_id(self, dispatch_id: int, transaction_id: str) -> None:
        """AI 서버에 보낼 유소견 요청 번호를 남긴다. 이전 요청의 콜백은 버리게 된다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            evaluation_transaction_id=transaction_id
        )

    async def mark_evaluation_edited(self, dispatch_id: int, edited_at: datetime) -> None:
        """관리자가 유소견을 바꾼 시각을 남긴다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(evaluation_edited_at=edited_at)

    async def find_small_checkup_ids_by_codes(self, codes: list[str]) -> dict[str, int]:
        """소검사 코드 → 번호. 없는 코드는 빠진다."""
        rows = await SmallCheckup.filter(code__in=codes).values_list("code", "id")
        return dict(rows)

    async def find_evaluations(self, dispatch_id: int) -> list[CheckupResultEvaluation]:
        """저장된 판정 결과. 넣은 순서로, 소검사를 함께 가져온다."""
        return (
            await CheckupResultEvaluation.filter(dispatch_id=dispatch_id)
            .select_related("small_checkup")
            .order_by("id")
        )
