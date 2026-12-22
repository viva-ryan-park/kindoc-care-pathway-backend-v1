from datetime import date

import pytest

from app.lib.masking import mask_birthday, mask_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("홍길동", "홍*동"),
        ("남궁민수", "남**수"),
        ("김수", "김*"),
        ("이", "*"),
        ("", ""),
    ],
)
def test_mask_name_keeps_first_and_last_letter(name: str, expected: str) -> None:
    assert mask_name(name) == expected


def test_mask_birthday_keeps_year_only() -> None:
    assert mask_birthday(date(1980, 1, 2)) == "1980-**-**"
