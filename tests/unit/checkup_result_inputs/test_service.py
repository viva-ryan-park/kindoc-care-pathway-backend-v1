"""ResultInputCheckupService 단위 테스트 — repository 를 mock 으로 바꿔 묶는 방식만 본다."""

from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.checkup_result_inputs.repository import ResultInputCheckupRepository
from app.checkup_result_inputs.schemas import ResultInputCheckupQuery
from app.checkup_result_inputs.service import ResultInputCheckupService
from app.db.models import MiddleCheckup


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(ResultInputCheckupRepository, instance=True)
    return mock


async def test_list_result_input_checkups_no_middle_skips_small_query(
    repository: AsyncMock,
) -> None:
    repository.find_middle_checkups.return_value = []

    result = await ResultInputCheckupService(repository).list_result_input_checkups(
        ResultInputCheckupQuery.model_validate({"search": "없음"})
    )

    assert result == []
    repository.find_middle_checkups.assert_awaited_once_with("없음")
    repository.find_result_input_small_checkups.assert_not_awaited()


async def test_list_result_input_checkups_asks_smalls_of_found_middles(
    repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_middle_checkups.return_value = [
        mocker.Mock(spec=MiddleCheckup, id=3, code="EX01"),
        mocker.Mock(spec=MiddleCheckup, id=5, code="EX02"),
    ]
    repository.find_result_input_small_checkups.return_value = []

    result = await ResultInputCheckupService(repository).list_result_input_checkups(
        ResultInputCheckupQuery.model_validate({})
    )

    assert result == []
    repository.find_middle_checkups.assert_awaited_once_with(None)
    repository.find_result_input_small_checkups.assert_awaited_once_with([3, 5])
