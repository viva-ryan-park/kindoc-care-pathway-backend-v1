from typing import Any

from tortoise.expressions import RawSQL

from app.checkup_items.schemas import LargeCheckupCreateData
from app.db.models import LargeCheckup, MiddleCheckup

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
