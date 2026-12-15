from enum import StrEnum


class CenterAccessScope(StrEnum):
    """센터 소속 병원 담당자가 볼 수 있는 데이터 범위."""

    # 소속 센터만
    CENTER = "CENTER"
    # 소속 센터의 병원대분류에 속한 센터 전체. 병원대분류가 있는 센터만 고를 수 있다.
    CENTER_GROUP = "CENTER_GROUP"
