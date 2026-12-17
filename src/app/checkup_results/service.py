import re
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
    CheckupResultDetailItem,
    CheckupResultDispatchCreateData,
    CheckupResultSummaryCreateData,
)
from app.db.models import SmallCheckup, SmallCheckupCriteria
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import SummaryKind
from app.lib.timezones import KST

# 종합소견 소분류. 결과 값으로 저장하지 않고 병원 원래 소견으로 저장한다 (2026-12-17 결정).
_SUMMARY_CHECKUP_CODE = "CH673"
_MALE = 1
# 이 판정 방식이면 수치로 범위를 보고, 아니면 양성·음성으로 본다 (기존과 같음).
_RANGE_GRAPH_TYPES = frozenset({1, 2, 3})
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
        if not request.is_third_party:
            raise ThirdPartyConsentRequiredError()
        empty_codes = [item.small_checkup_code for item in request.details if not item.value]
        if empty_codes:
            raise CheckupResultValueEmptyError(details=[{"smallCheckupCodes": empty_codes}])
        center_id = await self._center_id(request.center_code, account)

        summaries = [
            item.value
            for item in request.details
            if item.small_checkup_code == _SUMMARY_CHECKUP_CODE
        ]
        detail_items = [
            item for item in request.details if item.small_checkup_code != _SUMMARY_CHECKUP_CODE
        ]
        details = await self._details(detail_items, request.target_gender)
        # 조회 조건의 시각은 Tortoise 가 UTC 로 바꾸지 않아 직접 바꾼다 (저장은 UTC).
        checkup_date = datetime.combine(request.checkup_date, time.min, KST).astimezone(UTC)

        async with in_transaction():
            duplicate_id = await self.repository.find_duplicate_checkup_result_id(
                target_name=request.target_name,
                target_gender=request.target_gender,
                target_birthday=request.target_birthday,
                target_phone=request.target_phone,
                center_id=center_id,
                checkup_date=checkup_date,
            )
            if duplicate_id is not None:
                raise CheckupResultDuplicatedError(details=[{"checkupResultId": duplicate_id}])
            checkup_result = await self.repository.create_checkup_result(
                CheckupResultCreateData(
                    target_name=request.target_name,
                    target_gender=request.target_gender,
                    target_birthday=request.target_birthday,
                    center_id=center_id,
                    checkup_type=request.checkup_type,
                    checkup_date=checkup_date,
                )
            )
            await self.repository.create_checkup_result_details(checkup_result.id, details)
            dispatch = await self.repository.create_walk_in_dispatch(
                checkup_result.id,
                CheckupResultDispatchCreateData(
                    account_id=account.id,
                    target_phone=request.target_phone,
                    is_third_party=request.is_third_party,
                ),
            )
            for summary in summaries:
                await self.repository.create_checkup_result_summary(
                    dispatch.id,
                    CheckupResultSummaryCreateData(
                        summary=summary, status=SummaryKind.HUMAN_PRIMARY
                    ),
                )
            await self.audit_service.record(
                AuditEntry(
                    action=AuditAction.CHECKUP_RESULT_CREATED,
                    actor=account_actor(account),
                    target_type=AuditTargetType.CHECKUP_RESULT,
                    target_id=str(checkup_result.id),
                    after_value={
                        "center_id": center_id,
                        "checkup_type": request.checkup_type,
                        "checkup_date": request.checkup_date.isoformat(),
                        "detail_count": len(details),
                    },
                    ip_address=client.ip_address,
                    user_agent=client.user_agent,
                )
            )
        return CheckupResultCreateResponse(
            id=checkup_result.id, summary_state=dispatch.summary_state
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
        self, items: list[CheckupResultDetailItem], gender: int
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
