from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_details.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
)
from app.checkup_result_details.repository import CheckupResultDetailRepository
from app.checkup_result_details.schemas import (
    CheckupResultCheckup,
    CheckupResultDetailResponse,
    CheckupResultGroup,
    CheckupResultItem,
    CheckupResultSummaryItem,
    CheckupResultTarget,
)
from app.db.models import CheckupResultDetail, CheckupResultSummary
from app.enums.access_logs import AccessAction
from app.follow_up_reports.service import follow_up_send_state
from app.lib.timezones import to_kst


class CheckupResultDetailService:
    """검진 결과 상세. 등록·수정은 checkup_results 가 한다."""

    def __init__(
        self,
        repository: CheckupResultDetailRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service

    async def get_checkup_result(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultDetailResponse:
        """병원 담당자는 접근 범위 안의 운영 센터만 본다 (2026-12-17 결정).

        - 없음: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터: CheckupResultAccessDeniedError (403)

        본 뒤 열람 기록에 VIEW 를 남긴다.
        """
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        checkup_result = dispatch.checkup_result
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        details = await self.repository.find_details(checkup_result_id)
        summary = await self.repository.find_latest_summary(dispatch.id)
        hospital_summary = await self.repository.find_latest_hospital_summary(dispatch.id)
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        center = checkup_result.center
        return CheckupResultDetailResponse(
            id=checkup_result.id,
            resv_type=dispatch.resv_type,
            summary_state=dispatch.summary_state,
            send_state=follow_up_send_state(dispatch),
            target=CheckupResultTarget(
                name=checkup_result.target_name,
                gender=checkup_result.target_gender,
                birthday=checkup_result.target_birthday,
                phone=dispatch.target_phone,
                is_third_party=dispatch.is_third_party,
            ),
            checkup=CheckupResultCheckup(
                center_code=center.code,
                center_name=center.name_kor,
                checkup_type=checkup_result.checkup_type,
                checkup_date=to_kst(checkup_result.checkup_date).date(),
            ),
            result_groups=_to_groups(details),
            summary=_to_summary(summary),
            # 빈 글은 병원 소견을 지운 것이다 (2026-12-18 결정)
            hospital_summary=(hospital_summary.summary or None) if hospital_summary else None,
            # 목록의 등록(수정)일시와 같다
            edited_at=dispatch.summary_edited_at or dispatch.created_at,
            created_at=dispatch.created_at,
            account_name=None if dispatch.account is None else dispatch.account.name,
        )


def _to_groups(details: list[CheckupResultDetail]) -> list[CheckupResultGroup]:
    """대분류·중분류별로 묶는다. 처음 나온 순서, 그 안은 저장한 순서다 (기존과 같음).

    대분류는 소분류의 대분류다 (기존 차트와 같음).
    """
    groups: dict[tuple[str, str], CheckupResultGroup] = {}
    for detail in details:
        small_checkup = detail.small_checkup
        large = None if small_checkup is None else small_checkup.large_checkup
        middle = None if small_checkup is None else small_checkup.middle_checkup
        key = ("" if large is None else large.code, "" if middle is None else middle.code)
        group = groups.get(key)
        if group is None:
            group = CheckupResultGroup(
                large_checkup_code=key[0],
                large_checkup_name="" if large is None else large.name,
                middle_checkup_code=key[1],
                middle_checkup_name="" if middle is None else middle.name,
                items=[],
            )
            groups[key] = group
        group.items.append(_to_item(detail))
    return list(groups.values())


def _to_item(detail: CheckupResultDetail) -> CheckupResultItem:
    small_checkup = detail.small_checkup
    criteria = detail.small_checkup_criteria
    return CheckupResultItem(
        small_checkup_code="" if small_checkup is None else small_checkup.code,
        name="" if small_checkup is None else small_checkup.name,
        value=detail.value,
        unit=detail.unit,
        is_positive=detail.is_positive,
        is_warning=detail.is_warning,
        male_min=None if criteria is None else criteria.male_min,
        male_max=None if criteria is None else criteria.male_max,
        female_min=None if criteria is None else criteria.female_min,
        female_max=None if criteria is None else criteria.female_max,
        basic_graph_type=None if criteria is None else criteria.basic_graph_type,
        detail_graph_type=None if criteria is None else criteria.detail_graph_type,
    )


def _to_summary(summary: CheckupResultSummary | None) -> CheckupResultSummaryItem | None:
    if summary is None:
        return None
    return CheckupResultSummaryItem(summary=summary.summary, status=summary.status)
