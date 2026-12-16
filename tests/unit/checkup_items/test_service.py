"""CheckupItemService 단위 테스트 — repository 를 mock 으로 바꿔 업무 규칙만 본다."""

from unittest.mock import AsyncMock

import pytest
from pytest_mock import MockerFixture

from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.schemas import LargeCheckupTreeItem, MiddleCheckupTreeItem
from app.checkup_items.service import CheckupItemService
from app.db.models import LargeCheckup, MiddleCheckup


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    # autospec: 실제 repository 에 없는 메서드를 부르거나 인자를 틀리면 테스트가 실패한다.
    mock: AsyncMock = mocker.create_autospec(CheckupItemRepository, instance=True)
    return mock


@pytest.fixture
def service(repository: AsyncMock) -> CheckupItemService:
    return CheckupItemService(repository)


async def test_list_large_checkups_groups_middles_under_large(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.find_large_checkups.return_value = [
        LargeCheckup(id=1, code="CA1", name="혈액"),
        LargeCheckup(id=2, code="CA2", name="소변"),
    ]
    repository.find_middle_checkups.return_value = [
        MiddleCheckup(id=10, code="EX1", name="지질", large_checkup_id=1),
        MiddleCheckup(id=11, code="EX2", name="간", large_checkup_id=1),
    ]

    result = await service.list_large_checkups()

    assert result == [
        LargeCheckupTreeItem(
            id=1,
            code="CA1",
            name="혈액",
            middle_checkups=[
                MiddleCheckupTreeItem(id=10, code="EX1", name="지질"),
                MiddleCheckupTreeItem(id=11, code="EX2", name="간"),
            ],
        ),
        LargeCheckupTreeItem(id=2, code="CA2", name="소변", middle_checkups=[]),
    ]


async def test_list_large_checkups_no_large_returns_empty(
    service: CheckupItemService, repository: AsyncMock
) -> None:
    repository.find_large_checkups.return_value = []
    repository.find_middle_checkups.return_value = []

    result = await service.list_large_checkups()

    assert result == []
