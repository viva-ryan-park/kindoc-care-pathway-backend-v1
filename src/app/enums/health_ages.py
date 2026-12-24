from enum import StrEnum


class HealthAgeOrgan(StrEnum):
    """건강나이를 계산하는 부위. AI 서버가 쓰는 이름(소문자)을 대문자로 쓴다."""

    # 뼈
    OSTEO = "OSTEO"
    # 비만
    ADIPOSE = "ADIPOSE"
    # 신장
    NEPHRO = "NEPHRO"
    # 폐
    PULMO = "PULMO"
    # 간
    HEPATO = "HEPATO"
    # 심장
    CARDIO = "CARDIO"
