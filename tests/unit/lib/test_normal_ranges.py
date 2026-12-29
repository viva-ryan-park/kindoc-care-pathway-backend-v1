import pytest

from app.lib.normal_ranges import get_normal_range


@pytest.mark.parametrize(
    ("gender", "expected"),
    [(1, (40, 60)), (2, (50, 70)), (None, (50, 70))],
)
def test_get_normal_range_uses_female_range_unless_male(
    gender: int | None, expected: tuple[float, float]
) -> None:
    assert get_normal_range(gender, (40, 60), (50, 70)) == expected


def test_get_normal_range_treats_zero_as_no_limit() -> None:
    assert get_normal_range(1, (0, 60), (50, 70)) == (None, 60)
    assert get_normal_range(2, (40, 60), (50, 0)) == (50, None)
