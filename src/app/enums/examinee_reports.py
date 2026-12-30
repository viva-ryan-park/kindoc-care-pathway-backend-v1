from enum import StrEnum


class ExamineeReportType(StrEnum):
    """수검자가 알림톡 링크로 여는 보고서의 종류."""

    # 추적관찰 보고서
    FOLLOW_UP = "FOLLOW_UP"
    # 유소견 보고서
    EVALUATION = "EVALUATION"


class ExamineeAccessAction(StrEnum):
    """수검자가 알림톡 링크로 한 일."""

    # 본인인증을 마치고 보고서를 열었다.
    VIEW = "VIEW"
    # 본인인증은 했지만 대조하는 값이 검진 결과와 다르다.
    IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
