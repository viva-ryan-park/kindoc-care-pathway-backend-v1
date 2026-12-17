from app.db.models import SmallCheckup


class CheckupResultUploadRepository:
    async def find_result_input_small_checkups(self) -> list[SmallCheckup]:
        """결과 입력 대상이면서 사용 중인 소분류. 순서는 서비스가 정한다."""
        return await SmallCheckup.filter(is_result_use=True, is_active=True).only(
            "id", "code", "name", "unit"
        )
