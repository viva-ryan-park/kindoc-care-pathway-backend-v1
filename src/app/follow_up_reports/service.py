from collections.abc import Callable
from datetime import date, datetime, timedelta

from loguru import logger
from tortoise.transactions import in_transaction

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import PageData
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    Account,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultHealthAge,
    CheckupResultSummary,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import EndoscopyType, FollowUpSendState, SendState
from app.follow_up_reports.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    FollowUpSendNotReservedError,
)
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.schemas import (
    ClinicalEvidenceTokenResponse,
    EndoscopyReading,
    FollowUpReportCheckup,
    FollowUpReportGroup,
    FollowUpReportHealthAge,
    FollowUpReportItem,
    FollowUpReportListFilter,
    FollowUpReportListItem,
    FollowUpReportListQuery,
    FollowUpReportListResponse,
    FollowUpReportResponse,
    FollowUpReportTarget,
    FollowUpStateLogChanger,
    FollowUpStateLogItem,
    PreviewTokenResponse,
    SendReservationRequest,
    SendReservationResponse,
    SendStateResponse,
)
from app.health_ages.service import HealthAgeService
from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer, PreviewUserType
from app.lib.masking import mask_birthday, mask_name
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때
_DEFAULT_LIST_DAYS = 90
# 내시경 판독문에 넣는 소분류 코드. 경비내시경(CH241)은 넣지 않는다.
_ENDOSCOPY_TYPES = {
    # 위내시경, 수면 위내시경
    "CH238": EndoscopyType.GASTROSCOPY,
    "CH239": EndoscopyType.GASTROSCOPY,
    # 대장내시경, 수면 대장내시경, 위 + 대장 수면내시경
    "CH230": EndoscopyType.COLONOSCOPY,
    "CH231": EndoscopyType.COLONOSCOPY,
    "CH242": EndoscopyType.COLONOSCOPY,
}


class FollowUpReportService:
    """추적관찰 보고서. 목록, 보고서 조회, 상태 이력, 발송 예약과 취소가 있다."""

    def __init__(
        self,
        repository: FollowUpReportRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
        preview_token_issuer: PreviewTokenIssuer,
        health_age_service: HealthAgeService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        self.preview_token_issuer = preview_token_issuer
        self.health_age_service = health_age_service

    async def list_follow_up_reports(
        self, query: FollowUpReportListQuery, account: CurrentAccount, client: ClientInfo
    ) -> FollowUpReportListResponse:
        """추적관찰 목록.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 검색어를 넣은 조회만 열람 기록에 SEARCH 와 검색 조건을 남긴다.
        검진 타입은 고정하지 않는다.
        """
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        list_filter = FollowUpReportListFilter(
            date_type=query.date_type,
            start_date=start_date,
            end_date=end_date,
            start_at=kst_day_range(start_date)[0],
            end_at=kst_day_range(end_date)[1],
            search=query.search,
            checkup_type=query.checkup_type,
            resv_type=query.resv_type,
            center_codes=query.center_codes,
            is_correction_send_required=query.is_correction_send_required,
            center_ids=await self.center_service.find_accessible_center_ids(account),
        )
        page = await self.repository.find_dispatches_paged(list_filter, query.send_state, query)
        counts = await self.repository.count_send_states(list_filter)
        # 개인정보(이름·생년월일)로 찾은 조회만 남긴다. 저장소가 검색어로 거르는 조건과 같다.
        if query.search:
            await self.access_log_service.record(
                AccessEntry(
                    action=AccessAction.SEARCH,
                    account=account,
                    detail=query.model_copy(
                        update={"start_date": start_date, "end_date": end_date}
                    ).model_dump(mode="json", by_alias=True),
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )
        return FollowUpReportListResponse(
            items=[_to_list_item(dispatch, account) for dispatch in page.items],
            page_data=PageData(
                page=page.page, pages=page.pages, size=page.size, total=page.total or 0
            ),
            send_state_counts={state: counts.get(state, 0) for state in FollowUpSendState},
        )

    async def get_follow_up_report(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> FollowUpReportResponse:
        """추적관찰 보고서 한 벌. 지금 저장된 값으로 만든다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)

        열람 기록에 VIEW 를 남긴다. 관리자는 열람 사유가 없으면 여기서 막힌다.
        비어 있는 건강나이는 이때 AI 서버에서 다시 받는다. 받지 못해도 보고서는 열린다.
        """
        dispatch, _ = await self._check_access(
            await self.repository.find_report_dispatch(checkup_result_id), account
        )
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        health_ages = await self.health_age_service.get_health_ages(checkup_result_id)
        return await self._build_report(dispatch, health_ages)

    async def save_sent_report(self, checkup_result_id: int, sent_at: datetime) -> None:
        """지금 저장된 값으로 보고서 한 벌을 만들어 발송한 보고서로 남긴다.

        발송성공으로 바꾸는 트랜잭션 안에서 부른다. 하나라도 실패하면 함께 되돌린다.
        빈 건강나이는 여기서 받지 않는다. 발송하기 전에 HealthAgeService.fill_health_ages 로 채운다.

        - 없는 결과: CheckupResultNotFoundError (404)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            # 검진 결과 수정도 같은 줄을 먼저 잠근다. 고치는 도중의 값이 섞이지 않게 한다
            await self.repository.find_dispatches_for_update([checkup_result_id])
            dispatch = await self.repository.find_report_dispatch(checkup_result_id)
            if dispatch is None:
                raise CheckupResultNotFoundError()
            health_ages = await self.health_age_service.find_saved_health_ages(checkup_result_id)
            report = await self._build_report(dispatch, health_ages)
            await self.repository.create_sent_report(
                checkup_result_id, report.model_dump(mode="json", by_alias=False), sent_at
            )
        logger.info("sent_report_saved", checkup_result_id=checkup_result_id)

    async def list_state_logs(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> list[FollowUpStateLogItem]:
        """추적관찰 보고서 상태 이력. 최신순이고 숨기는 줄은 없다.

        병원 담당자가 보면 같은 그룹 병원 담당자가 아닌 변경자는 가린다.
        수검자 개인정보가 없어 열람 기록은 남기지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch, accessible_center_ids = await self._check_access(
            await self.repository.find_dispatch(checkup_result_id), account
        )
        logs = await self.repository.find_state_logs(dispatch.id)
        return [_to_state_log_item(log, accessible_center_ids) for log in logs]

    async def reserve_send(
        self, request: SendReservationRequest, account: CurrentAccount
    ) -> SendReservationResponse:
        """추적관찰 보고서를 발송 예약한다. 이미 예약했으면 날짜를 바꾼다.

        발송 상태는 보지 않는다 (성공 뒤 다시 예약도 된다).
        하나라도 안 되면 아무것도 예약하지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404, details 에 번호)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403, details 에 번호)
        """
        checkup_result_ids = list(dict.fromkeys(request.checkup_result_ids))
        async with in_transaction(DEFAULT_CONNECTION):
            dispatches = await self.repository.find_dispatches_for_update(checkup_result_ids)
            found = {dispatch.checkup_result_id for dispatch in dispatches}
            if missing := [id_ for id_ in checkup_result_ids if id_ not in found]:
                raise CheckupResultNotFoundError(details=[{"checkupResultIds": missing}])
            accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
            if accessible_center_ids is not None and (
                denied := _ids(
                    dispatches,
                    lambda dispatch: dispatch.checkup_result.center_id not in accessible_center_ids,
                )
            ):
                raise CheckupResultAccessDeniedError(details=[{"checkupResultIds": denied}])
            await self.repository.reserve_send(
                [dispatch.id for dispatch in dispatches], request.send_date, account.id
            )
        return SendReservationResponse(
            checkup_result_ids=checkup_result_ids, send_date=request.send_date
        )

    async def cancel_send(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> SendStateResponse:
        """추적관찰 보고서 발송 예약을 취소한다. 발송예약인 건만 받는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 발송예약이 아님: FollowUpSendNotReservedError (409)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatches = await self.repository.find_dispatches_for_update([checkup_result_id])
            dispatch, _ = await self._check_access(dispatches[0] if dispatches else None, account)
            if dispatch.send_state != SendState.WAIT:
                raise FollowUpSendNotReservedError()
            await self.repository.cancel_send(dispatch.id, account.id)
        return SendStateResponse(id=checkup_result_id, send_state=FollowUpSendState.CANCEL)

    async def issue_preview_token(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> PreviewTokenResponse:
        """추적관찰 보고서 미리보기 토큰과 검진 결과 키.

        토큰은 부른 계정으로 만든다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        dispatch, _ = await self._check_access(dispatch, account)
        token = self.preview_token_issuer.issue(account.user_key, _preview_user_type(account))
        # 토큰·키 값은 남기지 않는다. 번호만
        logger.info(
            "preview_token_issued", checkup_result_id=checkup_result_id, account_id=account.id
        )
        return PreviewTokenResponse(token=token, examinee_id=dispatch.checkup_result.result_key)

    def issue_clinical_evidence_token(
        self, account: CurrentAccount
    ) -> ClinicalEvidenceTokenResponse:
        """임상근거 보고서 토큰. 검진 결과 없이 부른 계정으로 만든다.

        내용은 미리보기 토큰과 같다. 관리자·병원 담당자 모두 받는다.
        """
        token = self.preview_token_issuer.issue(account.user_key, _preview_user_type(account))
        # 토큰 값은 남기지 않는다. 번호만
        logger.info("clinical_evidence_token_issued", account_id=account.id)
        return ClinicalEvidenceTokenResponse(token=token)

    async def _build_report(
        self, dispatch: CheckupResultDispatch, health_ages: list[CheckupResultHealthAge]
    ) -> FollowUpReportResponse:
        details = await self.repository.find_details(dispatch.checkup_result_id)
        hospital_summary = await self.repository.find_latest_hospital_summary(dispatch.id)
        return _to_report(dispatch, details, hospital_summary, health_ages)

    async def _check_access(
        self, dispatch: CheckupResultDispatch | None, account: CurrentAccount
    ) -> tuple[CheckupResultDispatch, list[int] | None]:
        """없으면 404, 다룰 수 없는 센터면 403.

        진행 상태와 다룰 수 있는 센터 번호(관리자는 None)를 돌려준다.
        """
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch, accessible_center_ids


def _preview_user_type(account: CurrentAccount) -> PreviewUserType:
    """미리보기 토큰의 계정 유형. 관리자 ADMIN, 병원 담당자 HOSPITAL."""
    return "ADMIN" if account.account_role == AccountRole.ADMIN else "HOSPITAL"


def follow_up_send_state(dispatch: CheckupResultDispatch) -> FollowUpSendState:
    """진행 상태 한 줄의 추적관찰 발송 상태. 저장소의 send_state_condition 과 같은 규칙이다."""
    if dispatch.send_state is None:
        return FollowUpSendState.AVAILABLE
    return FollowUpSendState(dispatch.send_state.value)


def _to_list_item(
    dispatch: CheckupResultDispatch, account: CurrentAccount
) -> FollowUpReportListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return FollowUpReportListItem(
        id=checkup_result.id,
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        center_code=center.code,
        center_name=center.name_kor,
        target_name=_target_name(checkup_result.target_name, account),
        target_birthday=_target_birthday(checkup_result.target_birthday, account),
        target_gender=checkup_result.target_gender,
        checkup_date=to_kst(checkup_result.checkup_date).date(),
        is_third_party=dispatch.is_third_party,
        send_state=follow_up_send_state(dispatch),
        edited_at=dispatch.last_edited_at,
        send_date=dispatch.send_date,
        is_changed_after_reservation=dispatch.is_changed_after_reservation,
        is_correction_send_required=dispatch.is_correction_send_required,
        account_name=None if dispatch.account is None else dispatch.account.name,
    )


def _to_report(
    dispatch: CheckupResultDispatch,
    details: list[CheckupResultDetail],
    hospital_summary: CheckupResultSummary | None,
    health_ages: list[CheckupResultHealthAge],
) -> FollowUpReportResponse:
    checkup_result = dispatch.checkup_result
    checkup_date = to_kst(checkup_result.checkup_date).date()
    birthday = checkup_result.target_birthday
    return FollowUpReportResponse(
        id=checkup_result.id,
        target=FollowUpReportTarget(
            name=mask_name(checkup_result.target_name),
            gender=checkup_result.target_gender,
            age=None if birthday is None else _age_on(birthday, checkup_date),
        ),
        checkup=FollowUpReportCheckup(
            center_name=checkup_result.center.name_kor,
            checkup_type=checkup_result.checkup_type,
            checkup_date=checkup_date,
        ),
        # 빈 글은 병원 소견을 지운 것이다
        hospital_summary=(hospital_summary.summary or None) if hospital_summary else None,
        endoscopy_readings=_to_endoscopy_readings(details),
        health_ages=[
            FollowUpReportHealthAge(
                organ=health_age.organ,
                health_age=health_age.health_age,
                peer_rank=health_age.peer_rank,
                best_age_difference=health_age.best_age_difference,
            )
            for health_age in health_ages
        ],
        result_groups=_to_report_groups(details),
    )


def _age_on(birthday: date, day: date) -> int:
    """그날의 만 나이."""
    is_before_birthday = (day.month, day.day) < (birthday.month, birthday.day)
    return day.year - birthday.year - int(is_before_birthday)


def _to_endoscopy_readings(details: list[CheckupResultDetail]) -> list[EndoscopyReading]:
    """내시경 판독문. 값이 비었거나 빈칸뿐이면 뺀다."""
    return [
        EndoscopyReading(
            endoscopy_type=endoscopy_type,
            name=detail.small_checkup.name,
            content=detail.value,
        )
        for detail in details
        if detail.small_checkup is not None
        and (endoscopy_type := _ENDOSCOPY_TYPES.get(detail.small_checkup.code)) is not None
        and detail.value.strip()
    ]


def _to_report_groups(details: list[CheckupResultDetail]) -> list[FollowUpReportGroup]:
    """대분류·중분류별로 묶는다. 처음 나온 순서, 그 안은 저장한 순서다."""
    groups: dict[tuple[str, str], FollowUpReportGroup] = {}
    for detail in details:
        small_checkup = detail.small_checkup
        large = None if small_checkup is None else small_checkup.large_checkup
        middle = None if small_checkup is None else small_checkup.middle_checkup
        key = ("" if large is None else large.code, "" if middle is None else middle.code)
        group = groups.get(key)
        if group is None:
            group = FollowUpReportGroup(
                large_checkup_code=key[0],
                large_checkup_name="" if large is None else large.name,
                middle_checkup_code=key[1],
                middle_checkup_name="" if middle is None else middle.name,
                items=[],
            )
            groups[key] = group
        group.items.append(_to_report_item(detail))
    return list(groups.values())


def _to_report_item(detail: CheckupResultDetail) -> FollowUpReportItem:
    small_checkup = detail.small_checkup
    criteria = detail.small_checkup_criteria
    return FollowUpReportItem(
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
        description="" if small_checkup is None else small_checkup.detail,
        method="" if small_checkup is None else small_checkup.method,
        precaution="" if small_checkup is None else small_checkup.precaution,
        target_gender=None if small_checkup is None else small_checkup.gender,
        sources=[] if small_checkup is None else _split_sources(small_checkup.method_source),
    )


def _split_sources(method_source: str) -> list[str]:
    """쉼표로 이은 출처를 나눈다. 빈칸뿐인 것은 뺀다."""
    return [source.strip() for source in method_source.split(",") if source.strip()]


def _to_state_log_item(
    log: CheckupResultDispatchStateLog, accessible_center_ids: list[int] | None
) -> FollowUpStateLogItem:
    changer = _visible_changer(log.account, accessible_center_ids)
    return FollowUpStateLogItem(
        id=log.id,
        send_state=FollowUpSendState(log.state),
        send_date=log.send_date,
        changed_at=log.created_at,
        changer=FollowUpStateLogChanger(id=changer.id, name=changer.name) if changer else None,
    )


def _visible_changer(
    account: Account | None, accessible_center_ids: list[int] | None
) -> Account | None:
    """관리자가 보면 모두, 병원 담당자가 보면 다룰 수 있는 센터의 병원 담당자만 보인다."""
    if account is None or accessible_center_ids is None:
        return account
    if account.account_role == AccountRole.USER and account.center_id in accessible_center_ids:
        return account
    return None


def _ids(
    dispatches: list[CheckupResultDispatch], condition: Callable[[CheckupResultDispatch], bool]
) -> list[int]:
    """조건에 맞는 진행 상태의 검진 결과 번호. 작은 번호부터."""
    return sorted(dispatch.checkup_result_id for dispatch in dispatches if condition(dispatch))


def _target_name(name: str, account: CurrentAccount) -> str:
    """관리자에게는 가린다. 병원 담당자는 자기 센터 수검자라 그대로 본다 (보안 기준서 AU-07)."""
    return mask_name(name) if account.account_role == AccountRole.ADMIN else name


def _target_birthday(birthday: date | None, account: CurrentAccount) -> str | None:
    """관리자에게는 연도만 보인다 (보안 기준서 AU-07)."""
    if birthday is None:
        return None
    return (
        mask_birthday(birthday)
        if account.account_role == AccountRole.ADMIN
        else birthday.isoformat()
    )
