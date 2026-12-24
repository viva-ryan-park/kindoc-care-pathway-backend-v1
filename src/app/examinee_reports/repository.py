from app.db.models import (
    CheckupResultDispatch,
    ExamineeAccessLog,
    SentFollowUpReport,
)
from app.enums.examinee_reports import ExamineeAccessAction


class ExamineeReportRepository:
    async def get_dispatch(self, report_key: str) -> CheckupResultDispatch | None:
        """보고서 링크의 키로 찾은 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result__result_key=report_key
        ).select_related("checkup_result__center")

    async def exists_sent_report(self, checkup_result_id: int) -> bool:
        """한 번이라도 발송성공했는지. 발송성공하면 보낸 보고서가 함께 저장된다."""
        return await SentFollowUpReport.exists(checkup_result_id=checkup_result_id)

    async def get_latest_sent_report(self, checkup_result_id: int) -> SentFollowUpReport | None:
        """가장 최근에 발송성공한 보고서. 정정 발송하면 나중 것이다."""
        return (
            await SentFollowUpReport.filter(checkup_result_id=checkup_result_id)
            .order_by("-sent_at", "-id")
            .first()
        )

    async def create_access_log(self, checkup_result_id: int, action: ExamineeAccessAction) -> None:
        await ExamineeAccessLog.create(checkup_result_id=checkup_result_id, action=action)
