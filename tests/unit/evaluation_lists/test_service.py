"""유소견 현황 목록의 탭별 정렬 순위 단위 테스트."""

import pytest

from app.enums.checkup_results import EvaluationListChip as Chip
from app.enums.checkup_results import EvaluationListTab as Tab
from app.evaluation_lists.service import get_list_priority

_MIXED = {
    1: frozenset({Chip.REVIEW_REQUIRED, Chip.UNSCHEDULED, Chip.SENT}),
    2: frozenset({Chip.REVIEW_REQUIRED, Chip.SCHEDULED, Chip.SENT}),
    3: frozenset({Chip.REVIEWED, Chip.FAILED, Chip.SENT}),
    4: frozenset({Chip.REVIEWED, Chip.UNSCHEDULED, Chip.SENT}),
    5: frozenset({Chip.REVIEWED, Chip.SCHEDULED, Chip.SENT}),
    6: frozenset({Chip.REVIEWED, Chip.SENT, Chip.CANCELED}),
}


@pytest.mark.parametrize(
    ("tab", "expected"),
    [
        (Tab.ALL, [1, 2, 3, 4, 5, 6]),
        (Tab.REVIEW, [1, 2, 3, 4, 5, 6]),
        # 발송 상태가 같으면 검토가 끝난 수검자가 먼저다
        (Tab.SEND, [3, 4, 1, 5, 2, 6]),
    ],
)
def test_mixed_send_states_follow_order_of_tab(tab: Tab, expected: list[int]) -> None:
    ordered = sorted([6, 4, 2, 5, 3, 1], key=lambda key: get_list_priority(tab, _MIXED[key]))

    assert ordered == expected


def test_classify_stages_come_first_and_pending_without_send_state_comes_last() -> None:
    expected = [
        frozenset({Chip.REGISTERED}),
        frozenset({Chip.CLASSIFYING}),
        frozenset({Chip.CLASSIFY_FAILED, Chip.REVIEW_REQUIRED}),
        frozenset({Chip.REVIEW_REQUIRED, Chip.CANCELED}),
        frozenset({Chip.REVIEW_REQUIRED}),
        frozenset({Chip.REVIEWED, Chip.FAILED}),
    ]

    everyone = [get_list_priority(Tab.ALL, chips) for chips in expected]
    classify = [get_list_priority(Tab.CLASSIFY, chips) for chips in expected[:3]]

    # 앞에서 뒤로 갈수록 순위 값이 커지고 겹치지 않는다
    assert everyone == sorted(set(everyone))
    assert classify == sorted(set(classify))
