import re
from dataclasses import dataclass
from datetime import UTC, datetime, time

from tortoise.transactions import in_transaction

from app.audit_logs.schemas import AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_results.exceptions import (
    CenterAccessDeniedError,
    CheckupCodeUnknownError,
    CheckupResultDuplicatedError,
    CheckupResultLockedError,
    CheckupResultNotAllowedError,
    CheckupResultValueEmptyError,
    CheckupResultValueInvalidError,
    ThirdPartyConsentRequiredError,
)
from app.checkup_results.repository import CheckupResultRepository
from app.checkup_results.schemas import (
    CheckupResultCreateData,
    CheckupResultCreateRequest,
    CheckupResultCreateResponse,
    CheckupResultDetailCreateData,
    CheckupResultDispatchCreateData,
    CheckupResultSaveResult,
    CheckupResultSummaryCreateData,
    CheckupResultValueData,
    WalkInCheckupResultData,
)
from app.db.models import CheckupResultDispatch, SmallCheckup, SmallCheckupCriteria
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import SummaryKind, SummaryState
from app.lib.timezones import KST

# 종합소견 소분류. 결과 값으로 저장하지 않고 병원 원래 소견으로 저장한다 (2026-12-17 결정).
_SUMMARY_CHECKUP_CODE = "CH673"
_MALE = 1
# 이 판정 방식이면 수치로 범위를 보고, 아니면 양성·음성으로 본다 (기존과 같음).
_RANGE_GRAPH_TYPES = frozenset({1, 2, 3})
# 감사 기록에 남기는 등록 방법
_SOURCE_SINGLE = "SINGLE"
_SOURCE_BULK = "BULK"
_POSITIVE = "양성"
_NEGATIVE = "음성"

# 결과 값 허용 형식 (기존 checkup_result/detail_value.py 와 같음). STRING 은 보지 않는다.
_UNSIGNED_INT = r"(0|[1-9][0-9]*)"
_FRACTION = r"(\.[0-9]{1,4})?"
_VALUE_PATTERNS = {
    SmallCheckupValueType.INT: re.compile(rf"-?{_UNSIGNED_INT}"),
    SmallCheckupValueType.UINT: re.compile(_UNSIGNED_INT),
    SmallCheckupValueType.DECIMAL: re.compile(rf"-?{_UNSIGNED_INT}{_FRACTION}"),
    SmallCheckupValueType.UDECIMAL: re.compile(rf"{_UNSIGNED_INT}{_FRACTION}"),
}


class CheckupResultService:
    def __init__(
        self,
        repository: CheckupResultRepository,
        audit_service: AuditLogService,
        center_service: CheckupCenterService,
    ) -> None:
        self.repository = repository
        self.audit_service = audit_service
        self.center_service = center_service

    async def create_checkup_result(
        self, request: CheckupResultCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultCreateResponse:
        """현장 검진 결과를 하나 등록하고 감사 기록을 남긴다.

        결과, 결과 값, 진행 상태(현장·등록완료), CH673 의 병원 원래 소견을 한 트랜잭션에 저장한다.

        - 정보제공동의 거짓: ThirdPartyConsentRequiredError (422)
        - 빈 결과 값: CheckupResultValueEmptyError (422)
        - 없는 병원코드: CenterCodeNotFoundError (404)
        - 운영하지 않는 센터: CenterNotOperatingError (422)
        - 다룰 수 없는 센터: CenterAccessDeniedError (403)
        - 없는 검사 코드: CheckupCodeUnknownError (422)
        - 결과 입력 대상이 아닌 항목: CheckupResultNotAllowedError (422)
        - 값 형식이 틀림: CheckupResultValueInvalidError (422)
        - 수검자·센터·검진일이 같은 결과가 있음: CheckupResultDuplicatedError (409)
        """
        prepared = await self._prepare(_walk_in_data(request), account)
        async with in_transaction():
            duplicate_id = await self._find_duplicate_id(prepared)
            if duplicate_id is not None:
                raise CheckupResultDuplicatedError(details=[{"checkupResultId": duplicate_id}])
            checkup_result_id, dispatch = await self._create(prepared, account)
            await self._record(
                AuditAction.CHECKUP_RESULT_CREATED,
                checkup_result_id,
                prepared,
                _SOURCE_SINGLE,
                account,
                client,
            )
        return CheckupResultCreateResponse(
            id=checkup_result_id, summary_state=dispatch.summary_state
        )

    async def save_bulk_checkup_result(
        self, data: WalkInCheckupResultData, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultSaveResult:
        """일괄 등록 한 줄을 저장한다. 같은 결과가 있으면 덮어쓴다 (2026-12-17 결정).

        검사는 개별 등록과 같고, 같은 결과가 있을 때만 다르다.
        - 소견확정 전이고 발송 상태가 없으면: 결과 값을 모두 바꾸고
          종합소견 상태를 등록완료로 되돌린다
        - 소견확정이거나 발송 상태가 있으면: CheckupResultLockedError (409)
        """
        prepared = await self._prepare(data, account)
        async with in_transaction():
            duplicate_id = await self._find_duplicate_id(prepared)
            if duplicate_id is None:
                checkup_result_id, _ = await self._create(prepared, account)
                action = AuditAction.CHECKUP_RESULT_CREATED
            else:
                checkup_result_id = duplicate_id
                await self._overwrite(duplicate_id, prepared, account)
                action = AuditAction.CHECKUP_RESULT_UPDATED
            await self._record(action, checkup_result_id, prepared, _SOURCE_BULK, account, client)
        return CheckupResultSaveResult(id=checkup_result_id, is_created=duplicate_id is None)

    async def _prepare(
        self, data: WalkInCheckupResultData, account: CurrentAccount
    ) -> _PreparedResult:
        """저장 전에 모든 검사를 한다. 검사 순서는 개별 등록에서 정한 그대로다."""
        if not data.is_third_party:
            raise ThirdPartyConsentRequiredError()
        empty_codes = [item.small_checkup_code for item in data.values if not item.value]
        if empty_codes:
            raise CheckupResultValueEmptyError(details=[{"smallCheckupCodes": empty_codes}])
        center_id = await self._center_id(data.center_code, account)

        summaries = [
            item.value for item in data.values if item.small_checkup_code == _SUMMARY_CHECKUP_CODE
        ]
        detail_items = [
            item for item in data.values if item.small_checkup_code != _SUMMARY_CHECKUP_CODE
        ]
        details = await self._details(detail_items, data.target_gender)
        # 조회 조건의 시각은 Tortoise 가 UTC 로 바꾸지 않아 직접 바꾼다 (저장은 UTC).
        checkup_date = datetime.combine(data.checkup_date, time.min, KST).astimezone(UTC)
        return _PreparedResult(
            data=data,
            center_id=center_id,
            checkup_date=checkup_date,
            details=details,
            summaries=summaries,
        )

    async def _find_duplicate_id(self, prepared: _PreparedResult) -> int | None:
        return await self.repository.find_duplicate_checkup_result_id(
            target_name=prepared.data.target_name,
            target_gender=prepared.data.target_gender,
            target_birthday=prepared.data.target_birthday,
            target_phone=prepared.data.target_phone,
            center_id=prepared.center_id,
            checkup_date=prepared.checkup_date,
        )

    async def _create(
        self, prepared: _PreparedResult, account: CurrentAccount
    ) -> tuple[int, CheckupResultDispatch]:
        data = prepared.data
        checkup_result = await self.repository.create_checkup_result(
            CheckupResultCreateData(
                target_name=data.target_name,
                target_gender=data.target_gender,
                target_birthday=data.target_birthday,
                center_id=prepared.center_id,
                checkup_type=data.checkup_type,
                checkup_date=prepared.checkup_date,
            )
        )
        await self.repository.create_checkup_result_details(checkup_result.id, prepared.details)
        dispatch = await self.repository.create_walk_in_dispatch(
            checkup_result.id, _dispatch_data(prepared, account)
        )
        await self._create_summaries(dispatch.id, prepared)
        return checkup_result.id, dispatch

    async def _overwrite(
        self, checkup_result_id: int, prepared: _PreparedResult, account: CurrentAccount
    ) -> None:
        dispatch = await self.repository.get_dispatch_for_update(checkup_result_id)
        if (
            dispatch.summary_state == SummaryState.SUMMARY_CONFIRM
            or dispatch.send_state is not None
        ):
            raise CheckupResultLockedError(details=[{"checkupResultId": checkup_result_id}])
        await self.repository.update_checkup_type(checkup_result_id, prepared.data.checkup_type)
        await self.repository.delete_checkup_result_details(checkup_result_id)
        await self.repository.create_checkup_result_details(checkup_result_id, prepared.details)
        await self.repository.reset_walk_in_dispatch(dispatch.id, _dispatch_data(prepared, account))
        await self._create_summaries(dispatch.id, prepared)

    async def _create_summaries(self, dispatch_id: int, prepared: _PreparedResult) -> None:
        # 소견은 고치지 않고 줄을 더한다. 덮어쓸 때도 새 병원 원래 소견을 한 줄 더한다.
        for summary in prepared.summaries:
            await self.repository.create_checkup_result_summary(
                dispatch_id,
                CheckupResultSummaryCreateData(summary=summary, status=SummaryKind.HUMAN_PRIMARY),
            )

    async def _record(
        self,
        action: AuditAction,
        checkup_result_id: int,
        prepared: _PreparedResult,
        source: str,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> None:
        # 건강정보는 남기지 않는다. 센터·타입·검진일·결과 값 개수·등록 방법만 남긴다.
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=account_actor(account),
                target_type=AuditTargetType.CHECKUP_RESULT,
                target_id=str(checkup_result_id),
                after_value={
                    "center_id": prepared.center_id,
                    "checkup_type": prepared.data.checkup_type,
                    "checkup_date": prepared.data.checkup_date.isoformat(),
                    "detail_count": len(prepared.details),
                    "source": source,
                },
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )

    async def _center_id(self, center_code: str, account: CurrentAccount) -> int:
        """병원코드의 센터 번호. 운영 중이고 계정이 다룰 수 있는 센터여야 한다."""
        center_id = await self.center_service.get_center_id_by_code(center_code)
        await self.center_service.ensure_center_operating(center_id)
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if accessible_center_ids is not None and center_id not in accessible_center_ids:
            raise CenterAccessDeniedError()
        return center_id

    async def _details(
        self, items: list[CheckupResultValueData], gender: int
    ) -> list[CheckupResultDetailCreateData]:
        """결과 값을 검사하고 저장할 값으로 바꾼다. 검사는 기존과 같은 순서로 한다."""
        codes = [item.small_checkup_code for item in items]
        small_checkups = {
            small_checkup.code: small_checkup
            for small_checkup in await self.repository.find_small_checkups_by_codes(codes)
        }
        unknown_codes = [code for code in codes if code not in small_checkups]
        if unknown_codes:
            raise CheckupCodeUnknownError(details=[{"smallCheckupCodes": unknown_codes}])
        not_allowed_codes = [code for code in codes if not small_checkups[code].is_result_use]
        if not_allowed_codes:
            raise CheckupResultNotAllowedError(details=[{"smallCheckupCodes": not_allowed_codes}])
        invalid_items = [
            {"smallCheckupCode": item.small_checkup_code, "valueType": value_type}
            for item in items
            if not _is_valid_value(
                item.value, value_type := small_checkups[item.small_checkup_code].value_type
            )
        ]
        if invalid_items:
            raise CheckupResultValueInvalidError(details=invalid_items)

        active_criteria: dict[int, SmallCheckupCriteria] = {
            criteria.small_checkup_id: criteria
            for criteria in await self.repository.find_active_criterias(
                [small_checkup.id for small_checkup in small_checkups.values()]
            )
        }
        details = []
        for item in items:
            small_checkup = small_checkups[item.small_checkup_code]
            criteria = active_criteria.get(small_checkup.id)
            details.append(
                CheckupResultDetailCreateData(
                    small_checkup_id=small_checkup.id,
                    small_checkup_criteria_id=None if criteria is None else criteria.id,
                    value=item.value,
                    unit=small_checkup.unit,
                    is_positive=None if criteria is None else criteria.is_positive,
                    is_warning=_is_warning(item.value, small_checkup, criteria, gender),
                )
            )
        return details


@dataclass(frozen=True)
class _PreparedResult:
    """검사를 마치고 저장할 준비가 된 결과."""

    data: WalkInCheckupResultData
    center_id: int
    checkup_date: datetime
    details: list[CheckupResultDetailCreateData]
    summaries: list[str]


def _walk_in_data(request: CheckupResultCreateRequest) -> WalkInCheckupResultData:
    return WalkInCheckupResultData(
        target_name=request.target_name,
        target_gender=request.target_gender,
        target_birthday=request.target_birthday,
        target_phone=request.target_phone,
        is_third_party=request.is_third_party,
        center_code=request.center_code,
        checkup_type=request.checkup_type,
        checkup_date=request.checkup_date,
        values=tuple(
            CheckupResultValueData(small_checkup_code=item.small_checkup_code, value=item.value)
            for item in request.details
        ),
    )


def _dispatch_data(
    prepared: _PreparedResult, account: CurrentAccount
) -> CheckupResultDispatchCreateData:
    return CheckupResultDispatchCreateData(
        account_id=account.id,
        target_phone=prepared.data.target_phone,
        is_third_party=prepared.data.is_third_party,
        summary_edited_at=datetime.now(UTC),
    )


def _is_valid_value(value: str, value_type: SmallCheckupValueType) -> bool:
    pattern = _VALUE_PATTERNS.get(value_type)
    return pattern is None or pattern.fullmatch(value) is not None


def _is_warning(
    value: str,
    small_checkup: SmallCheckup,
    criteria: SmallCheckupCriteria | None,
    gender: int,
) -> bool:
    """기준을 벗어났는지 (기존 get_warning·get_positive_warning 과 같음)."""
    if criteria is None:
        return False
    if criteria.detail_graph_type in _RANGE_GRAPH_TYPES:
        try:
            number = float(value)
        except ValueError as error:
            # 기존도 수치 판정 항목에 숫자가 아닌 값이 오면 등록하지 않았다.
            raise CheckupResultValueInvalidError(
                details=[
                    {
                        "smallCheckupCode": small_checkup.code,
                        "valueType": small_checkup.value_type,
                    }
                ]
            ) from error
        if gender == _MALE:
            return _is_out_of_range(number, criteria.male_min, criteria.male_max)
        return _is_out_of_range(number, criteria.female_min, criteria.female_max)
    return (criteria.is_positive is False and value == _POSITIVE) or (
        criteria.is_positive is True and value == _NEGATIVE
    )


def _is_out_of_range(number: float, minimum: float | None, maximum: float | None) -> bool:
    # 기존과 같이 0 도 "기준 없음"으로 본다 (2026-12-17 결정). 예: 청력 0~25 에서 -10 은 정상.
    if minimum and maximum:
        return not minimum <= number <= maximum
    if minimum:
        return number < minimum
    if maximum:
        return number > maximum
    return False
