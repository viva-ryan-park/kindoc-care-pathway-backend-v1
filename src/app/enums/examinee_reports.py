from enum import StrEnum


class ExamineeAccessAction(StrEnum):
    """수검자가 알림톡 링크로 한 일."""

    # 본인인증을 마치고 보고서를 열었다.
    VIEW = "VIEW"
    # 본인인증은 했지만 이름·생년월일·성별·연락처가 검진 결과와 다르다.
    IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
