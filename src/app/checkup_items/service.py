from collections import defaultdict

from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.schemas import LargeCheckupTreeItem, MiddleCheckupTreeItem


class CheckupItemService:
    def __init__(self, repository: CheckupItemRepository) -> None:
        self.repository = repository

    async def list_large_checkups(self) -> list[LargeCheckupTreeItem]:
        """분류 나무. 대분류·중분류 모두 코드 뒤 숫자 순서."""
        larges = await self.repository.find_large_checkups()
        middles = await self.repository.find_middle_checkups()
        middles_by_large: defaultdict[int, list[MiddleCheckupTreeItem]] = defaultdict(list)
        for middle in middles:
            middles_by_large[middle.large_checkup_id].append(
                MiddleCheckupTreeItem(id=middle.id, code=middle.code, name=middle.name)
            )
        return [
            LargeCheckupTreeItem(
                id=large.id,
                code=large.code,
                name=large.name,
                middle_checkups=middles_by_large[large.id],
            )
            for large in larges
        ]
