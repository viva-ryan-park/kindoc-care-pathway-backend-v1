"""CheckupResultValueService 단위 테스트 — repository 를 mock 으로 바꿔 검사·경고 계산만 본다.

등록 서비스 테스트에서 옮겼다 (checkup_results 를 나눌 때). 검사 내용은 그대로다.
"""

from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.checkup_result_values.exceptions import (
    CheckupCodeUnknownError,
    CheckupResultNotAllowedError,
    CheckupResultValueInvalidError,
)
from app.checkup_result_values.repository import CheckupResultValueRepository
from app.checkup_result_values.service import CheckupResultValueService
from app.checkup_results.schemas import CheckupResultDetailCreateData, CheckupResultValueData
from app.db.models import SmallCheckup, SmallCheckupCriteria
from app.enums.checkup_items import SmallCheckupValueType


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultValueRepository, instance=True)
    mock.find_small_checkups_by_codes.return_value = []
    mock.find_active_criterias.return_value = []
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> CheckupResultValueService:
    return CheckupResultValueService(repository)


def _small_checkup(
    mocker: MockerFixture,
    *,
    id: int = 131,
    code: str = "CH131",
    unit: str = "mg/dL",
    is_result_use: bool = True,
    is_active: bool = True,
    value_type: SmallCheckupValueType = SmallCheckupValueType.STRING,
) -> SmallCheckup:
    small_checkup: SmallCheckup = mocker.Mock(
        spec=SmallCheckup,
        id=id,
        code=code,
        unit=unit,
        is_result_use=is_result_use,
        is_active=is_active,
        value_type=value_type,
    )
    return small_checkup


def _criteria(
    mocker: MockerFixture,
    *,
    id: int = 900,
    small_checkup_id: int = 131,
    male: tuple[float | None, float | None] = (40, 60),
    female: tuple[float | None, float | None] = (50, 70),
    detail_graph_type: int = 1,
    is_positive: bool | None = None,
) -> SmallCheckupCriteria:
    criteria: SmallCheckupCriteria = mocker.Mock(
        spec=SmallCheckupCriteria,
        id=id,
        small_checkup_id=small_checkup_id,
        male_min=male[0],
        male_max=male[1],
        female_min=female[0],
        female_max=female[1],
        detail_graph_type=detail_graph_type,
        is_positive=is_positive,
    )
    return criteria


def _items(*values: tuple[str, str]) -> list[CheckupResultValueData]:
    return [CheckupResultValueData(small_checkup_code=code, value=value) for code, value in values]


async def _detail(
    service: CheckupResultValueService,
    repository: AsyncMock,
    mocker: MockerFixture,
    *,
    value: str,
    gender: int = 1,
    criteria: SmallCheckupCriteria | None = None,
) -> CheckupResultDetailCreateData:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_active_criterias.return_value = [] if criteria is None else [criteria]

    details = await service.build_details(_items(("CH131", value)), gender)

    return details[0]


async def test_build_details_returns_details_with_criteria(
    service: CheckupResultValueService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_active_criterias.return_value = [_criteria(mocker)]

    details = await service.build_details(_items(("CH131", "55")), 1)

    repository.find_small_checkups_by_codes.assert_awaited_once_with(["CH131"])
    repository.find_active_criterias.assert_awaited_once_with([131])
    assert details == [
        CheckupResultDetailCreateData(
            small_checkup_id=131,
            small_checkup_criteria_id=900,
            value="55",
            unit="mg/dL",
            is_positive=None,
            is_warning=False,
        )
    ]


async def test_build_details_unknown_codes_raises_code_unknown_with_codes(
    service: CheckupResultValueService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]

    with pytest.raises(CheckupCodeUnknownError) as error:
        await service.build_details(_items(("CH131", "55"), ("CH99998", "1"), ("CH99999", "2")), 1)

    assert error.value.details == [{"smallCheckupCodes": ["CH99998", "CH99999"]}]


async def test_build_details_not_result_use_raises_not_allowed(
    service: CheckupResultValueService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker, is_result_use=False)
    ]

    with pytest.raises(CheckupResultNotAllowedError) as error:
        await service.build_details(_items(("CH131", "55")), 1)

    assert error.value.details == [{"smallCheckupCodes": ["CH131"]}]


async def test_build_details_inactive_raises_not_allowed_with_codes(
    service: CheckupResultValueService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    # 사용 중지 항목은 결과 입력 대상이 아닌 항목과 같게 막는다 (2026-12-17 결정).
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker),
        _small_checkup(mocker, id=132, code="CH132", is_active=False),
        _small_checkup(mocker, id=133, code="CH133", is_result_use=False),
    ]

    with pytest.raises(CheckupResultNotAllowedError) as error:
        await service.build_details(_items(("CH131", "55"), ("CH132", "1"), ("CH133", "2")), 1)

    assert error.value.details == [{"smallCheckupCodes": ["CH132", "CH133"]}]


@pytest.mark.parametrize(
    ("value_type", "value"),
    [
        (SmallCheckupValueType.INT, "1.5"),
        (SmallCheckupValueType.INT, "01"),
        (SmallCheckupValueType.UINT, "-1"),
        (SmallCheckupValueType.DECIMAL, "1.23456"),
        (SmallCheckupValueType.DECIMAL, "abc"),
        (SmallCheckupValueType.UDECIMAL, "-0.5"),
    ],
)
async def test_build_details_wrong_format_raises_value_invalid(
    service: CheckupResultValueService,
    repository: AsyncMock,
    mocker: MockerFixture,
    value_type: SmallCheckupValueType,
    value: str,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker, value_type=value_type)
    ]

    with pytest.raises(CheckupResultValueInvalidError) as error:
        await service.build_details(_items(("CH131", value)), 1)

    assert error.value.details == [{"smallCheckupCode": "CH131", "valueType": value_type}]


@pytest.mark.parametrize(
    ("value_type", "value"),
    [
        (SmallCheckupValueType.INT, "-12"),
        (SmallCheckupValueType.UINT, "0"),
        (SmallCheckupValueType.DECIMAL, "-1.2345"),
        (SmallCheckupValueType.UDECIMAL, "10.5"),
        (SmallCheckupValueType.STRING, "음성"),
    ],
)
async def test_build_details_right_format_returns_detail(
    service: CheckupResultValueService,
    repository: AsyncMock,
    mocker: MockerFixture,
    value_type: SmallCheckupValueType,
    value: str,
) -> None:
    repository.find_small_checkups_by_codes.return_value = [
        _small_checkup(mocker, value_type=value_type)
    ]

    details = await service.build_details(_items(("CH131", value)), 1)

    assert [detail.value for detail in details] == [value]


async def test_build_details_text_value_for_range_criteria_raises_value_invalid(
    service: CheckupResultValueService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_small_checkups_by_codes.return_value = [_small_checkup(mocker)]
    repository.find_active_criterias.return_value = [_criteria(mocker, detail_graph_type=3)]

    with pytest.raises(CheckupResultValueInvalidError) as error:
        await service.build_details(_items(("CH131", "정상")), 1)

    assert error.value.details == [
        {"smallCheckupCode": "CH131", "valueType": SmallCheckupValueType.STRING}
    ]


async def test_build_details_without_criteria_has_no_warning(
    service: CheckupResultValueService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    detail = await _detail(service, repository, mocker, value="양성")

    assert detail.small_checkup_criteria_id is None
    assert detail.is_positive is None
    assert detail.is_warning is False


@pytest.mark.parametrize(
    ("gender", "value", "is_warning"),
    [
        (1, "40", False),
        (1, "60", False),
        (1, "39.9", True),
        (1, "60.1", True),
        (2, "45", True),
        (2, "65", False),
    ],
)
async def test_build_details_range_warning_uses_gender_range(
    service: CheckupResultValueService,
    repository: AsyncMock,
    mocker: MockerFixture,
    gender: int,
    value: str,
    is_warning: bool,
) -> None:
    detail = await _detail(
        service, repository, mocker, value=value, gender=gender, criteria=_criteria(mocker)
    )

    assert detail.is_warning is is_warning


@pytest.mark.parametrize(
    ("male", "value", "is_warning"),
    [
        # 기존과 같이 0 은 "기준 없음"이다 (2026-12-17 결정).
        ((0, 25), "-10", False),
        ((0, 25), "26", True),
        ((40, None), "39", True),
        ((40, None), "1000", False),
        ((None, 89), "90", True),
        ((None, 89), "-5", False),
        ((None, None), "1000", False),
    ],
)
async def test_build_details_range_warning_treats_zero_and_empty_as_no_bound(
    service: CheckupResultValueService,
    repository: AsyncMock,
    mocker: MockerFixture,
    male: tuple[float | None, float | None],
    value: str,
    is_warning: bool,
) -> None:
    detail = await _detail(
        service, repository, mocker, value=value, criteria=_criteria(mocker, male=male)
    )

    assert detail.is_warning is is_warning


@pytest.mark.parametrize(
    ("is_positive", "value", "is_warning"),
    [
        (False, "양성", True),
        (False, "음성", False),
        (True, "음성", True),
        (True, "양성", False),
        (None, "양성", False),
    ],
)
async def test_build_details_text_criteria_warning_uses_positive(
    service: CheckupResultValueService,
    repository: AsyncMock,
    mocker: MockerFixture,
    is_positive: bool | None,
    value: str,
    is_warning: bool,
) -> None:
    criteria = _criteria(mocker, detail_graph_type=5, is_positive=is_positive)

    detail = await _detail(service, repository, mocker, value=value, criteria=criteria)

    assert detail.is_warning is is_warning
    assert detail.is_positive is is_positive
