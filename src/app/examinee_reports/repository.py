from app.db.models import CheckupResultDispatch, ExamineeAccessLog
from app.enums.examinee_reports import ExamineeAccessAction


class ExamineeReportRepository:
    async def get_dispatch(self, report_key: str) -> CheckupResultDispatch | None:
        """보고서 링크의 키로 찾은 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result__result_key=report_key
        ).select_related("checkup_result__center")

    async def create_access_log(self, checkup_result_id: int, action: ExamineeAccessAction) -> None:
        await ExamineeAccessLog.create(checkup_result_id=checkup_result_id, action=action)
