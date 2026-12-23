from datetime import date, datetime

from app.checkup_results.schemas import (
    CheckupResultCreateData,
    CheckupResultDetailCreateData,
    CheckupResultDispatchCreateData,
    CheckupResultSummaryCreateData,
)
from app.db.models import (
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
)
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    FollowUpSendState,
    ReservationType,
    SendState,
    SummaryKind,
    SummaryState,
)


class CheckupResultRepository:
    async def find_duplicate_checkup_result_id(
        self,
        *,
        target_name: str,
        target_gender: int,
        target_birthday: date,
        target_phone: str,
        center_id: int,
        checkup_date: datetime,
        exclude_id: int | None = None,
    ) -> int | None:
        """수검자·센터·검진일이 같은 검진 결과 번호. 일괄 등록이 덮어쓰는 기준과 같다.

        수정할 때는 고치는 결과 자신을 exclude_id 로 뺀다.
        """
        queryset = CheckupResult.filter(
            target_name=target_name,
            target_gender=target_gender,
            target_birthday=target_birthday,
            center_id=center_id,
            checkup_date=checkup_date,
            dispatch__target_phone=target_phone,
        )
        if exclude_id is not None:
            queryset = queryset.exclude(id=exclude_id)
        checkup_result = await queryset.order_by("id").first().only("id")
        if checkup_result is None:
            return None
        checkup_result_id: int = checkup_result.id
        return checkup_result_id

    async def create_checkup_result(
        self, data: CheckupResultCreateData, *, result_key: str
    ) -> CheckupResult:
        return await CheckupResult.create(
            result_key=result_key,
            target_name=data.target_name,
            target_gender=data.target_gender,
            target_birthday=data.target_birthday,
            center_id=data.center_id,
            checkup_type=data.checkup_type,
            checkup_date=data.checkup_date,
            identity_key=data.identity_key,
        )

    async def create_checkup_result_details(
        self, checkup_result_id: int, details: list[CheckupResultDetailCreateData]
    ) -> None:
        await CheckupResultDetail.bulk_create(
            [
                CheckupResultDetail(
                    checkup_result_id=checkup_result_id,
                    small_checkup_id=detail.small_checkup_id,
                    small_checkup_criteria_id=detail.small_checkup_criteria_id,
                    value=detail.value,
                    unit=detail.unit,
                    is_positive=detail.is_positive,
                    is_warning=detail.is_warning,
                )
                for detail in details
            ]
        )

    async def create_walk_in_dispatch(
        self, checkup_result_id: int, data: CheckupResultDispatchCreateData
    ) -> CheckupResultDispatch:
        """현장 등록의 진행 상태 한 줄. 종합소견·유소견 상태는 칸 기본값(등록완료)이다."""
        return await CheckupResultDispatch.create(
            checkup_result_id=checkup_result_id,
            account_id=data.account_id,
            resv_type=ReservationType.WALK_IN,
            target_phone=data.target_phone,
            is_third_party=data.is_third_party,
            summary_edited_at=data.summary_edited_at,
        )

    async def create_checkup_result_summary(
        self, dispatch_id: int, data: CheckupResultSummaryCreateData
    ) -> None:
        await CheckupResultSummary.create(
            dispatch_id=dispatch_id,
            summary=data.summary,
            status=data.status,
            account_id=data.account_id,
        )

    async def find_latest_hospital_summary(self, dispatch_id: int) -> str | None:
        """지금 병원 소견 글. 없거나 지웠으면(빈 글) None."""
        summary = (
            await CheckupResultSummary.filter(
                dispatch_id=dispatch_id, status=SummaryKind.HUMAN_PRIMARY
            )
            .order_by("-id")
            .first()
        )
        return (summary.summary or None) if summary else None

    async def get_dispatch_for_update(self, checkup_result_id: int) -> CheckupResultDispatch:
        """덮어쓰기 전에 진행 상태 한 줄을 잠그고 읽는다.

        트랜잭션 안에서 부른다.
        """
        return await CheckupResultDispatch.select_for_update().get(
            checkup_result_id=checkup_result_id
        )

    async def find_dispatch_for_update(
        self, checkup_result_id: int
    ) -> CheckupResultDispatch | None:
        """수정 전에 진행 상태와 검진 결과를 잠그고 읽는다. 트랜잭션 안에서 부른다."""
        return (
            await CheckupResultDispatch.select_for_update()
            .select_related("checkup_result")
            .get_or_none(checkup_result_id=checkup_result_id)
        )

    async def find_detail_values(self, checkup_result_id: int) -> list[tuple[int | None, str]]:
        """저장된 결과 값 (소분류 번호, 값). 수정할 때 바뀌었는지 볼 때 쓴다."""
        rows: list[tuple[int | None, str]] = await CheckupResultDetail.filter(
            checkup_result_id=checkup_result_id
        ).values_list("small_checkup_id", "value")
        return rows

    async def update_checkup_result(
        self, checkup_result_id: int, data: CheckupResultCreateData
    ) -> None:
        await CheckupResult.filter(id=checkup_result_id).update(
            target_name=data.target_name,
            target_gender=data.target_gender,
            target_birthday=data.target_birthday,
            center_id=data.center_id,
            checkup_type=data.checkup_type,
            checkup_date=data.checkup_date,
            identity_key=data.identity_key,
        )

    async def update_checkup_type(self, checkup_result_id: int, checkup_type: CheckupType) -> None:
        await CheckupResult.filter(id=checkup_result_id).update(checkup_type=checkup_type)

    async def delete_checkup_result_details(self, checkup_result_id: int) -> None:
        await CheckupResultDetail.filter(checkup_result_id=checkup_result_id).delete()

    async def reset_walk_in_dispatch(
        self, dispatch_id: int, data: CheckupResultDispatchCreateData
    ) -> None:
        """덮어쓸 때 등록한 사람·동의·소견 수정 시각을 바꾸고 종합소견 상태를 등록완료로 되돌린다.

        연락처는 같은 결과를 찾는 기준이라 이미 같고, 예약 방식은 바꾸지 않는다.
        """
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            account_id=data.account_id,
            is_third_party=data.is_third_party,
            summary_state=SummaryState.REGISTERED,
            summary_edited_at=data.summary_edited_at,
        )

    async def update_walk_in_dispatch(
        self, dispatch_id: int, data: CheckupResultDispatchCreateData
    ) -> None:
        """수정할 때 등록한 사람·연락처·동의·소견 수정 시각을 바꾸고
        종합소견 상태를 등록완료로 되돌린다. 예약 방식은 바꾸지 않는다.
        """
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            account_id=data.account_id,
            target_phone=data.target_phone,
            is_third_party=data.is_third_party,
            summary_state=SummaryState.REGISTERED,
            summary_edited_at=data.summary_edited_at,
        )

    async def has_been_sent(self, dispatch_id: int) -> bool:
        """추적관찰 보고서를 한 번이라도 발송성공했는지. 지금 발송 상태가 아니라 이력으로 본다."""
        return await CheckupResultDispatchStateLog.exists(
            dispatch_id=dispatch_id,
            state_type=DispatchStateType.SEND,
            state=SendState.SUCCESS,
        )

    async def mark_changed_after_reservation(self, dispatch_id: int) -> None:
        """예약 후 결과 변경을 켠다. 끄는 일은 발송 예약과 예약 취소가 한다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(is_changed_after_reservation=True)

    async def mark_correction_send_required(self, dispatch_id: int) -> None:
        """정정 발송 필요를 켠다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(is_correction_send_required=True)

    async def create_summary_state_log(
        self, dispatch_id: int, state: SummaryState, account_id: int
    ) -> None:
        """종합소견 상태 이력 한 줄. 상태를 정하거나 바꾼 곳에서 같은 트랜잭션 안에 부른다."""
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id,
            account_id=account_id,
            state_type=DispatchStateType.SUMMARY,
            state=state,
        )

    async def create_send_available_log(self, dispatch_id: int, account_id: int) -> None:
        """추적관찰 보고서 발송가능 이력 한 줄. 등록하는 트랜잭션 안에서 부른다.

        진행 상태의 send_state 는 발송예약 전이라 비워 둔다.
        """
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id,
            account_id=account_id,
            state_type=DispatchStateType.SEND,
            state=FollowUpSendState.AVAILABLE,
        )
