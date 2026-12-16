from typing import Any

from tortoise.expressions import Q, RawSQL

from app.checkup_items.schemas import (
    LargeCheckupCreateData,
    MiddleCheckupCreateData,
    SmallCheckupCreateData,
)
from app.db.models import LargeCheckup, MiddleCheckup, SmallCheckup, SmallCheckupCriteria

# 분류 코드는 영문 두 글자(CA, EX) 뒤에 숫자다. 문자 순서로는 CA10 이 CA2 보다 앞이므로
# 세 번째 글자부터를 숫자로 바꿔 정렬한다.
# 검색하면 다른 분류 테이블과 조인하므로 테이블 이름을 붙인다.
_LARGE_CODE_NUMBER = "CAST(SUBSTRING(large_checkups.code, 3) AS UNSIGNED)"
_MIDDLE_CODE_NUMBER = "CAST(SUBSTRING(middle_checkups.code, 3) AS UNSIGNED)"
_SMALL_CODE_NUMBER = "CAST(SUBSTRING(small_checkups.code, 3) AS UNSIGNED)"


class CheckupItemRepository:
    async def find_large_checkups(self, *, search: str | None = None) -> list[LargeCheckup]:
        """코드 뒤 숫자 순서.

        search: 대분류 또는 그 아래 중분류의 이름·코드에 이 글자가 들어간 대분류만.
        """
        queryset = LargeCheckup.all()
        if search is not None:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(code__icontains=search)
                | Q(middle_checkups__name__icontains=search)
                | Q(middle_checkups__code__icontains=search)
            ).distinct()
        return await queryset.annotate(code_number=RawSQL(_LARGE_CODE_NUMBER)).order_by(
            "code_number", "id"
        )

    async def find_middle_checkups(self, *, search: str | None = None) -> list[MiddleCheckup]:
        """코드 뒤 숫자 순서.

        search: 중분류 또는 그 위 대분류의 이름·코드에 이 글자가 들어간 중분류만.
        대분류가 맞으면 그 아래 중분류가 모두 나온다.
        """
        queryset = MiddleCheckup.all()
        if search is not None:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(code__icontains=search)
                | Q(large_checkup__name__icontains=search)
                | Q(large_checkup__code__icontains=search)
            )
        return await queryset.annotate(code_number=RawSQL(_MIDDLE_CODE_NUMBER)).order_by(
            "code_number", "id"
        )

    async def find_small_checkups(
        self,
        *,
        large_checkup_id: int | None = None,
        middle_checkup_id: int | None = None,
        search: str | None = None,
        is_active: bool | None = None,
        is_result_use: bool | None = None,
        is_evaluation_use: bool | None = None,
    ) -> list[SmallCheckup]:
        """코드 뒤 숫자 순서. 응답에 중분류 이름이 들어가므로 함께 가져온다. 조건은 모두 AND.

        search: 검사 이름 또는 코드에 이 글자가 들어간 소분류만.
        """
        queryset = SmallCheckup.all().select_related("middle_checkup")
        if large_checkup_id is not None:
            queryset = queryset.filter(large_checkup_id=large_checkup_id)
        if middle_checkup_id is not None:
            queryset = queryset.filter(middle_checkup_id=middle_checkup_id)
        if search is not None:
            queryset = queryset.filter(Q(name__icontains=search) | Q(code__icontains=search))
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)
        if is_result_use is not None:
            queryset = queryset.filter(is_result_use=is_result_use)
        if is_evaluation_use is not None:
            queryset = queryset.filter(is_evaluation_use=is_evaluation_use)
        return await queryset.annotate(code_number=RawSQL(_SMALL_CODE_NUMBER)).order_by(
            "code_number", "id"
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

    async def get_small_checkup(self, small_checkup_id: int) -> SmallCheckup | None:
        """응답에 대분류·중분류가 들어가므로 함께 가져온다."""
        return await SmallCheckup.get_or_none(id=small_checkup_id).select_related(
            "large_checkup", "middle_checkup"
        )

    async def get_small_checkup_for_update(self, small_checkup_id: int) -> SmallCheckup | None:
        """트랜잭션이 끝날 때까지 행을 잠근다. 같은 소분류의 해석 기준을 동시에 바꾸면
        한쪽이 기다리므로 지금 쓰는 기준이 둘이 되지 않는다."""
        return await SmallCheckup.select_for_update().get_or_none(id=small_checkup_id)

    async def exists_small_checkup_code(self, code: str) -> bool:
        return await SmallCheckup.filter(code=code).exists()

    async def create_small_checkup(self, data: SmallCheckupCreateData) -> SmallCheckup:
        """받지 않는 칸은 모델 기본값. 기본값이 없는 글 칸은 빈 문자열로 둔다."""
        return await SmallCheckup.create(
            code=data.code,
            name=data.name,
            large_checkup_id=data.large_checkup_id,
            middle_checkup_id=data.middle_checkup_id,
            unit=data.unit,
            value_type=data.value_type,
            is_active=data.is_active,
            is_result_use=data.is_result_use,
            detail="",
            precaution="",
            method="",
        )

    async def update_small_checkup(
        self, small_checkup: SmallCheckup, changes: dict[str, Any]
    ) -> None:
        """changes: 바꿀 DB 칸 이름과 새 값."""
        await small_checkup.update_from_dict(changes).save()

    async def get_active_criteria(self, small_checkup_id: int) -> SmallCheckupCriteria | None:
        """지금 쓰는 해석 기준. 소분류마다 하나다."""
        return await SmallCheckupCriteria.get_or_none(
            small_checkup_id=small_checkup_id, is_active=True
        )

    async def replace_criteria(
        self, small_checkup_id: int, values: dict[str, Any]
    ) -> SmallCheckupCriteria:
        """지금 기준을 끄고 새 기준을 넣는다. 기준 행은 고치지 않는다 (이 테이블이 이력이다).

        values: 해석 기준 DB 칸 이름과 값 11개.
        """
        await SmallCheckupCriteria.filter(small_checkup_id=small_checkup_id, is_active=True).update(
            is_active=False
        )
        return await SmallCheckupCriteria.create(
            small_checkup_id=small_checkup_id, is_active=True, **values
        )
