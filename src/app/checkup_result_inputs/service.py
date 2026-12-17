"""결과 입력용 검사항목 목록 (종합소견 등록·수정 화면의 검사항목 추가).

검사항목 관리(checkup_items)는 관리자 전용이고 service 가 400줄을 넘어 하위 도메인으로 둔다.
"""

from app.checkup_result_inputs.repository import ResultInputCheckupRepository
from app.checkup_result_inputs.schemas import (
    ResultInputCheckupGroup,
    ResultInputCheckupQuery,
    ResultInputSmallCheckup,
)


class ResultInputCheckupService:
    def __init__(self, repository: ResultInputCheckupRepository) -> None:
        self.repository = repository

    async def list_result_input_checkups(
        self, query: ResultInputCheckupQuery
    ) -> list[ResultInputCheckupGroup]:
        """결과 입력 대상이면서 사용 중인 소분류를 중분류로 묶는다 (기존 usage=result 와 같음).

        사용 중지 소분류는 뺀다 (2026-12-17 결정, 기존과 다름). 소분류가 없는 중분류는 뺀다.
        """
        middle_checkups = await self.repository.find_middle_checkups(query.search)
        if not middle_checkups:
            return []
        small_checkups: dict[int, list[ResultInputSmallCheckup]] = {}
        for small in await self.repository.find_result_input_small_checkups(
            [middle.id for middle in middle_checkups]
        ):
            small_checkups.setdefault(small.middle_checkup_id, []).append(
                ResultInputSmallCheckup(
                    code=small.code,
                    name=small.name,
                    unit=small.unit,
                    sub_title=small.sub_title or "",
                )
            )
        return [
            ResultInputCheckupGroup(
                middle_checkup_code=middle.code,
                middle_checkup_name=middle.name,
                small_checkups=small_checkups[middle.id],
            )
            for middle in middle_checkups
            if middle.id in small_checkups
        ]
