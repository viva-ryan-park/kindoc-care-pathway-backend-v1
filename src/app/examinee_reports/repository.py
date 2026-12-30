from app.db.models import (
    CheckupResultDispatch,
    CheckupResultEvaluationSendSchedule,
    ExamineeAccessLog,
)
from app.enums.examinee_reports import ExamineeAccessAction


class ExamineeReportRepository:
    async def get_dispatch(self, report_key: str) -> CheckupResultDispatch | None:
        """보고서 링크의 키로 찾은 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result__result_key=report_key
        ).select_related("checkup_result__center")

    async def exists_sent_evaluation_alimtalk(self, dispatch_id: int) -> bool:
        """유소견 알림톡을 메시지허브에 한 번이라도 넣었는지. 발송 결과는 보지 않는다."""
        return await CheckupResultEvaluationSendSchedule.filter(
            dispatch_id=dispatch_id, msghub_registered_at__isnull=False
        ).exists()

    async def create_access_log(self, checkup_result_id: int, action: ExamineeAccessAction) -> None:
        await ExamineeAccessLog.create(checkup_result_id=checkup_result_id, action=action)
