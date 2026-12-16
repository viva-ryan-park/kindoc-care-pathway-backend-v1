from typing import Any

from tortoise.expressions import RawSQL

from app.checkup_items.schemas import LargeCheckupCreateData, MiddleCheckupCreateData
from app.db.models import LargeCheckup, MiddleCheckup, SmallCheckup

# 분류 코드는 영문 두 글자(CA, EX) 뒤에 숫자다. 문자 순서로는 CA10 이 CA2 보다 앞이므로
# 세 번째 글자부터를 숫자로 바꿔 정렬한다.
_CODE_NUMBER = "CAST(SUBSTRING(code, 3) AS UNSIGNED)"


class CheckupItemRepository:
    async def find_large_checkups(self) -> list[LargeCheckup]:
        """코드 뒤 숫자 순서."""
        return (
            await LargeCheckup.all()
            .annotate(code_number=RawSQL(_CODE_NUMBER))
            .order_by("code_number", "id")
        )

    async def find_middle_checkups(self) -> list[MiddleCheckup]:
        """코드 뒤 숫자 순서."""
        return (
            await MiddleCheckup.all()
            .annotate(code_number=RawSQL(_CODE_NUMBER))
            .order_by("code_number", "id")
        )

    async def get_large_checkup(self, large_checkup_id: int) -> LargeCheckup | None:
        return await LargeCheckup.get_or_none(id=large_checkup_id)

    async def exists_large_checkup_code(self, code: str) -> bool:
        return await LargeCheckup.filter(code=code).exists()

    async def create_large_checkup(self, data: LargeCheckupCreateData) -> LargeCheckup:
        return await LargeCheckup.create(code=data.code, name=data.name)

    async def update_large_checkup(
        self, large_checkup: LargeCheckup, changes: dict[str, Any]
    ) -> None:
        """changes: 바꿀 DB 칸 이름과 새 값."""
        await large_checkup.update_from_dict(changes).save()

    async def get_middle_checkup(self, middle_checkup_id: int) -> MiddleCheckup | None:
        return await MiddleCheckup.get_or_none(id=middle_checkup_id)

    async def exists_middle_checkup_code(self, code: str) -> bool:
        return await MiddleCheckup.filter(code=code).exists()

    async def create_middle_checkup(self, data: MiddleCheckupCreateData) -> MiddleCheckup:
        return await MiddleCheckup.create(
            code=data.code, name=data.name, large_checkup_id=data.large_checkup_id
        )

    async def update_middle_checkup(
        self, middle_checkup: MiddleCheckup, changes: dict[str, Any]
    ) -> None:
        """changes: 바꿀 DB 칸 이름과 새 값."""
        await middle_checkup.update_from_dict(changes).save()

    async def update_small_checkups_large_checkup(
        self, middle_checkup_id: int, large_checkup_id: int
    ) -> int:
        """중분류 아래 소분류의 대분류를 바꾼다. 바꾼 줄 수를 돌려준다."""
        return await SmallCheckup.filter(middle_checkup_id=middle_checkup_id).update(
            large_checkup_id=large_checkup_id
        )
