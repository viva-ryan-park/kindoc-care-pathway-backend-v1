from enum import StrEnum


class AccountRole(StrEnum):
    """계정 롤. 병원 담당자는 소속 센터 데이터만, 관리자는 모든 센터를 다룬다 (SFR-001)."""

    USER = "USER"
    ADMIN = "ADMIN"


class AccessService(StrEnum):
    """계정이 접속할 수 있는 서비스. 롤(AccountRole)과 다른 정보다.

    기존 is_admin_user·is_hospital_user·is_enterprise_user 처럼 접속 서비스를 나눈다. 지금은 하나다.
    """

    PATHWAY = "PATHWAY"
