from enum import StrEnum


class SmallCheckupValueType(StrEnum):
    """소분류 결과값 허용 형식. 결과를 등록할 때 값 형식 검사에 쓴다 (기존과 같음)."""

    # 형식 검사 없음
    STRING = "STRING"
    # 정수 (음수 허용)
    INT = "INT"
    # 0 이상 정수
    UINT = "UINT"
    # 실수 (음수 허용, 소수점 아래 4자리까지)
    DECIMAL = "DECIMAL"
    # 0 이상 실수 (소수점 아래 4자리까지)
    UDECIMAL = "UDECIMAL"
