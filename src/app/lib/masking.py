"""개인정보를 화면에 가려 보여 주는 함수 (보안 기준서 AU-07).

저장된 값은 바꾸지 않는다. 응답을 만들 때만 쓴다.
"""

from datetime import date

_MASK = "*"
# 이 글자 수 이하면 첫 글자만 남긴다. 두 글자 이름에서 끝 글자까지 남기면 다 보인다.
_SHORT_NAME_LENGTH = 2


def mask_name(name: str) -> str:
    """첫 글자와 끝 글자만 남긴다. 두 글자는 첫 글자만, 한 글자는 모두 가린다.

    홍길동 → 홍*동, 남궁민수 → 남**수, 김수 → 김*, 이 → *
    """
    if len(name) <= 1:
        return _MASK * len(name)
    if len(name) <= _SHORT_NAME_LENGTH:
        return name[0] + _MASK * (len(name) - 1)
    return name[0] + _MASK * (len(name) - 2) + name[-1]


def mask_birthday(birthday: date) -> str:
    """연도만 남긴다. 1980-01-02 → 1980-**-**"""
    return f"{birthday.year:04d}-**-**"
