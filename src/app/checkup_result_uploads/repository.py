from app.db.models import SmallCheckup


class CheckupResultUploadRepository:
    async def find_result_input_small_checkups(self) -> list[SmallCheckup]:
        """결과 입력 대상이면서 사용 중인 소분류. 순서는 서비스가 정한다."""
        return await SmallCheckup.filter(is_result_use=True, is_active=True).only(
            "id", "code", "name", "unit"
        )

    async def find_existing_codes(self, codes: list[str]) -> set[str]:
        """DB 에 있는 소분류 코드. 사용 여부·결과 입력 대상은 보지 않는다."""
        if not codes:
            return set()
        found = await SmallCheckup.filter(code__in=codes).values_list("code", flat=True)
        return {str(code) for code in found}
