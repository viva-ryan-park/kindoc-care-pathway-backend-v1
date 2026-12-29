import pytest

from app.lib.texts import normalize_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  금식하고 오세요 \n", "금식하고 오세요"),
        ("첫 줄\r\n둘째 줄\r셋째 줄", "첫 줄\n둘째 줄\n셋째 줄"),
        (" \r\n ", ""),
    ],
)
def test_normalize_text(text: str, expected: str) -> None:
    assert normalize_text(text) == expected
