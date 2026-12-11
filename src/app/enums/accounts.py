from enum import StrEnum


class AccountType(StrEnum):
    """계정 유형. 병원 담당자는 소속 센터 데이터만, 관리자는 모든 센터를 다룬다 (SFR-001)."""

    USER = "USER"
    ADMIN = "ADMIN"
