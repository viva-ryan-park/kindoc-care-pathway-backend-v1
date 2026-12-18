"""결과 값 검사 (개별 등록·일괄 등록·수정이 함께 쓴다).

checkup_results/service.py 가 400줄을 넘어 하위 도메인으로 나눴다 (규약 §1.2).
"""

import re

from app.checkup_result_values.exceptions import (
    CheckupCodeUnknownError,
    CheckupResultNotAllowedError,
    CheckupResultValueInvalidError,
)
from app.checkup_result_values.repository import CheckupResultValueRepository
from app.checkup_results.schemas import CheckupResultDetailCreateData, CheckupResultValueData
from app.db.models import SmallCheckup, SmallCheckupCriteria
from app.enums.checkup_items import SmallCheckupValueType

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


class CheckupResultValueService:
    def __init__(self, repository: CheckupResultValueRepository) -> None:
        self.repository = repository

    def reject_codes(self, codes: list[str]) -> None:
        """결과 값으로 받지 않는 코드. 있으면 CheckupResultNotAllowedError (422)."""
        if codes:
            raise CheckupResultNotAllowedError(details=[{"smallCheckupCodes": codes}])

    async def build_details(
        self, items: list[CheckupResultValueData], gender: int
    ) -> list[CheckupResultDetailCreateData]:
        """결과 값을 검사하고 저장할 값으로 바꾼다. 검사는 기존과 같은 순서로 한다.

        - 없는 검사 코드: CheckupCodeUnknownError (422)
        - 결과 입력 대상이 아니거나 사용 중지인 항목: CheckupResultNotAllowedError (422)
        - 값 형식이 틀림, 수치 판정 항목에 숫자가 아님: CheckupResultValueInvalidError (422)
        """
        codes = [item.small_checkup_code for item in items]
        small_checkups = {
            small_checkup.code: small_checkup
            for small_checkup in await self.repository.find_small_checkups_by_codes(codes)
        }
        unknown_codes = [code for code in codes if code not in small_checkups]
        if unknown_codes:
            raise CheckupCodeUnknownError(details=[{"smallCheckupCodes": unknown_codes}])
        # 사용 중지 항목도 결과를 받지 않는다 (2026-12-17 결정, 기존과 다름).
        not_allowed_codes = [
            code
            for code in codes
            if not (small_checkups[code].is_result_use and small_checkups[code].is_active)
        ]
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
