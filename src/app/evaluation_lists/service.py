"""유소견 현황 목록. 검사별 상태를 수검자마다 모아 탭·칩으로 거르고 정렬한다."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from tortoise.transactions import in_transaction

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import PageData
from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupResultDispatch, CheckupResultEvaluation
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    EVALUATION_TAB_CHIPS,
    EvaluationLevel,
    EvaluationListChip,
    EvaluationListTab,
    EvaluationReviewStatus,
    EvaluationState,
)
from app.evaluation_categories.service import EvaluationCategoryService
from app.evaluation_lists.exceptions import EvaluationCategoryNotFoundError
from app.evaluation_lists.repository import EvaluationListRepository
from app.evaluation_lists.schemas import (
    EvaluationListCategoryCount,
    EvaluationListFilter,
    EvaluationListFinding,
    EvaluationListItem,
    EvaluationListJudgment,
    EvaluationListQuery,
    EvaluationListResponse,
    EvaluationListRow,
    EvaluationListSendCount,
)
from app.evaluation_states.service import (
    EvaluationStateService,
    ItemStatus,
    PatientStatus,
    derive_patient_status,
    get_item_chip,
    get_item_filter_chips,
)
from app.evaluations.service import CONFIRMABLE_EVALUATION_STATES, find_visible_account
from app.lib.masking import mask_birthday, mask_name
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때
_DEFAULT_LIST_DAYS = 90
# 판정할 검사가 검진 결과에 있는지 볼 상태. 결과등록은 AI 에 보내기 전이라 보지 않는다
_TARGET_CHECK_STATES = (EvaluationState.AI_PROCESSING, EvaluationState.AI_FAILURE)

# 정렬에서 앞에 두는 칩 순서
_CLASSIFY_ORDER = (
    EvaluationListChip.REGISTERED,
    EvaluationListChip.CLASSIFYING,
    EvaluationListChip.CLASSIFY_FAILED,
)
_REVIEW_ORDER = (EvaluationListChip.REVIEW_REQUIRED, EvaluationListChip.REVIEWED)
_SEND_ORDER = (
    EvaluationListChip.FAILED,
    EvaluationListChip.UNSCHEDULED,
    EvaluationListChip.SCHEDULED,
    EvaluationListChip.SENT,
    EvaluationListChip.CANCELED,
)
_LEVEL_ORDER = (EvaluationLevel.HIGH, EvaluationLevel.MEDIUM, EvaluationLevel.LOW)


@dataclass
class _Judgments:
    """수검자 한 명의 판정 대상 검사를 모은 값."""

    items: list[ItemStatus] = field(default_factory=list)
    # 정상이 아닌 판정의 (카테고리, 그 검사가 맞는 칩)
    findings: list[tuple[str, frozenset[EvaluationListChip]]] = field(default_factory=list)
    unclassified_count: int = 0
    send_round: int = 0


@dataclass(frozen=True)
class _Patient:
    """목록에 나올 수검자 한 명."""

    row: EvaluationListRow
    status: PatientStatus
    judgments: _Judgments

    def has_category(self, category: str, chips: frozenset[EvaluationListChip]) -> bool:
        """이 카테고리에 정상이 아닌 판정이 있고 그 검사가 칩 가운데 하나에 맞는지."""
        return any(name == category and own & chips for name, own in self.judgments.findings)


class EvaluationListService:
    def __init__(
        self,
        repository: EvaluationListRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
        category_service: EvaluationCategoryService,
        evaluation_state_service: EvaluationStateService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        self.category_service = category_service
        self.evaluation_state_service = evaluation_state_service

    async def list_evaluations(
        self, query: EvaluationListQuery, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationListResponse:
        """유소견 현황 목록.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 검색어를 넣은 조회만 열람 기록에 SEARCH 와 검색 조건을 남긴다.

        - 없는 카테고리: EvaluationCategoryNotFoundError (400)
        """
        categories = [category.name for category in await self.category_service.list_categories()]
        if unknown := sorted(set(query.categories or []) - set(categories)):
            raise EvaluationCategoryNotFoundError(details=[{"categories": unknown}])
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        list_filter = EvaluationListFilter(
            date_type=query.date_type,
            start_at=kst_day_range(start_date)[0],
            end_at=kst_day_range(end_date)[1],
            search=query.search,
            center_codes=query.center_codes,
            center_ids=accessible_center_ids,
        )
        # 읽는 도중에 분류가 끝나도 상태와 판정이 같은 시점의 값이 되게 한다
        async with in_transaction(DEFAULT_CONNECTION):
            response = await self._build_list(query, categories, list_filter, account)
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
        return response

    async def _build_list(
        self,
        query: EvaluationListQuery,
        categories: list[str],
        list_filter: EvaluationListFilter,
        account: CurrentAccount,
    ) -> EvaluationListResponse:
        # 상태와 건수는 검사를 모두 모아야 정해져서 기간 안의 수검자를 다 읽은 뒤 페이지를 자른다
        patients = await self._find_patients(list_filter)
        chips = EVALUATION_TAB_CHIPS[query.tab] if query.chip is None else frozenset({query.chip})
        # 판정할 검사가 없는 수검자는 드는 칩이 없어 어느 탭에도 나오지 않는다
        in_tab = [patient for patient in patients if patient.status.chips & chips]
        selected = [
            patient
            for patient in in_tab
            if not query.categories
            or any(patient.has_category(category, chips) for category in query.categories)
        ]
        selected.sort(key=lambda patient: _sort_key(query.tab, patient))
        start = (query.page - 1) * query.size
        return EvaluationListResponse(
            items=await self._to_items(
                selected[start : start + query.size], list_filter.center_ids, account
            ),
            page_data=PageData(
                page=query.page,
                pages=-(-len(selected) // query.size),
                size=query.size,
                total=len(selected),
            ),
            tab_counts={
                tab: sum(bool(patient.status.chips & tab_chips) for patient in patients)
                for tab, tab_chips in EVALUATION_TAB_CHIPS.items()
            },
            chip_counts={
                chip: sum(chip in patient.status.chips for patient in patients)
                for chip in EvaluationListChip
            },
            category_counts=[
                EvaluationListCategoryCount(
                    name=category,
                    count=sum(patient.has_category(category, chips) for patient in in_tab),
                )
                for category in categories
            ],
        )

    async def _find_patients(self, list_filter: EvaluationListFilter) -> list[_Patient]:
        """조건에 맞는 수검자와 그 상태."""
        rows = await self.repository.find_rows(list_filter)
        all_unresolved_ids = await self.evaluation_state_service.find_all_unresolved_ids(
            [row.dispatch_id for row in rows if row.evaluation_state == EvaluationState.AI_FAILURE]
        )
        # 분류가 끝나지 않은 결과에 남은 판정은 지금 검사값으로 낸 것이 아니라 읽지 않는다
        judgments = _group_judgments(
            await self.repository.find_judgments(
                [
                    row.dispatch_id
                    for row in rows
                    if row.evaluation_state in CONFIRMABLE_EVALUATION_STATES
                    or row.dispatch_id in all_unresolved_ids
                ]
            )
        )
        target_check_ids = [
            row.checkup_result_id for row in rows if row.evaluation_state in _TARGET_CHECK_STATES
        ]
        no_target_ids = set(target_check_ids) - await self.repository.find_result_ids_with_targets(
            target_check_ids
        )
        return [
            _Patient(
                row=row,
                status=derive_patient_status(
                    row.evaluation_state,
                    judgments[row.dispatch_id].items,
                    has_unclassified=judgments[row.dispatch_id].unclassified_count > 0,
                    is_all_unresolved=row.dispatch_id in all_unresolved_ids,
                    has_no_targets=row.checkup_result_id in no_target_ids,
                ),
                judgments=judgments[row.dispatch_id],
            )
            for row in rows
        ]

    async def _to_items(
        self,
        patients: list[_Patient],
        accessible_center_ids: list[int] | None,
        account: CurrentAccount,
    ) -> list[EvaluationListItem]:
        if not patients:
            return []
        ids = [patient.row.dispatch_id for patient in patients]
        dispatches = await self.repository.find_dispatches(ids)
        findings: dict[int, list[CheckupResultEvaluation]] = defaultdict(list)
        for evaluation in await self.repository.find_findings(
            [patient.row.dispatch_id for patient in patients if patient.judgments.items]
        ):
            findings[evaluation.dispatch_id].append(evaluation)
        events = await self.repository.find_latest_staff_events(ids)
        items = []
        for patient in patients:
            dispatch_id = patient.row.dispatch_id
            event = events.get(dispatch_id)
            editor = find_visible_account(event.account if event else None, accessible_center_ids)
            items.append(
                _to_list_item(
                    patient,
                    dispatches[dispatch_id],
                    _to_findings(findings[dispatch_id]),
                    account_name=None if editor is None else editor.name,
                    viewer=account,
                )
            )
        return items


def _group_judgments(rows: Iterable[EvaluationListJudgment]) -> dict[int, _Judgments]:
    """진행 상태 번호 → 모은 값. 없는 번호는 빈 값을 준다."""
    grouped: dict[int, _Judgments] = defaultdict(_Judgments)
    for row in rows:
        judgments = grouped[row.dispatch_id]
        if row.level is None:
            judgments.unclassified_count += row.review_status != EvaluationReviewStatus.CONFIRMED
            continue
        if row.review_status is None or row.send_status is None:
            continue
        item = ItemStatus(row.review_status, row.send_status)
        judgments.items.append(item)
        judgments.send_round = max(judgments.send_round, row.send_round)
        if row.level != EvaluationLevel.LOW and row.category is not None:
            judgments.findings.append((row.category, get_item_filter_chips(item)))
    return grouped


def get_list_priority(
    tab: EvaluationListTab, chips: frozenset[EvaluationListChip]
) -> tuple[int, int]:
    """탭에서 할 일이 먼저 보이는 순위. 여러 칩에 들면 가장 앞선 칩으로 정한다."""

    def rank(order: tuple[EvaluationListChip, ...]) -> int:
        return next((index for index, chip in enumerate(order) if chip in chips), len(order))

    match tab:
        case EvaluationListTab.CLASSIFY:
            return rank(_CLASSIFY_ORDER), 0
        case EvaluationListTab.REVIEW:
            return rank(_REVIEW_ORDER), rank(_SEND_ORDER)
        case EvaluationListTab.SEND:
            # 발송 탭은 남은 검토가 없는 수검자를 먼저 본다
            return rank(_SEND_ORDER), rank(_REVIEW_ORDER[::-1])
        case EvaluationListTab.ALL:
            return rank(_CLASSIFY_ORDER + _REVIEW_ORDER), rank(_SEND_ORDER)


def _sort_key(tab: EvaluationListTab, patient: _Patient) -> tuple[tuple[int, int], float, int, int]:
    """순위 → 등록(수정)일시 최근 순 → 검진일 최근 순 → 번호 순."""
    row = patient.row
    return (
        get_list_priority(tab, patient.status.chips),
        -row.edited_at.timestamp(),
        -to_kst(row.checkup_date).toordinal(),
        row.dispatch_id,
    )


def _to_findings(evaluations: list[CheckupResultEvaluation]) -> list[EvaluationListFinding]:
    findings = [
        EvaluationListFinding(
            name=evaluation.small_checkup.name,
            category=evaluation.small_checkup.evaluation_group,
            # 저장소가 판정이 있는 검사만 읽는다
            level=EvaluationLevel(evaluation.level),
        )
        for evaluation in evaluations
    ]
    return sorted(findings, key=lambda finding: (_LEVEL_ORDER.index(finding.level), finding.name))


def _to_list_item(
    patient: _Patient,
    dispatch: CheckupResultDispatch,
    findings: list[EvaluationListFinding],
    *,
    account_name: str | None,
    viewer: CurrentAccount,
) -> EvaluationListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    judgments = patient.judgments
    counts = Counter(get_item_chip(item) for item in judgments.items)
    return EvaluationListItem(
        id=checkup_result.id,
        target_name=_target_name(checkup_result.target_name, viewer),
        target_birthday=_target_birthday(checkup_result.target_birthday, viewer),
        target_gender=checkup_result.target_gender,
        center_code=center.code,
        center_name=center.name_kor,
        checkup_date=to_kst(checkup_result.checkup_date).date(),
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        edited_at=patient.row.edited_at,
        patient_state=patient.status.state,
        review_required_count=(
            counts[EvaluationListChip.REVIEW_REQUIRED] + judgments.unclassified_count
        ),
        unclassified_count=judgments.unclassified_count,
        send_round=judgments.send_round,
        send_count=EvaluationListSendCount(
            unscheduled=counts[EvaluationListChip.UNSCHEDULED],
            scheduled=counts[EvaluationListChip.SCHEDULED],
            sent=counts[EvaluationListChip.SENT],
            failed=counts[EvaluationListChip.FAILED],
            canceled=counts[EvaluationListChip.CANCELED],
        ),
        findings=findings,
        account_name=account_name,
    )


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
