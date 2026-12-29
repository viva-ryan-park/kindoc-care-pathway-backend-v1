from enum import StrEnum


class AccessAction(StrEnum):
    """개인정보를 본 일 (기획 T30). 기능이 늘면 여기에 추가한다."""

    # 수검자 목록(유소견·추적관찰)을 검색어로 찾았다. detail 에 검색 조건.
    SEARCH = "SEARCH"
    # 수검자 상세(검진 결과·유소견·유소견 보고서·추적관찰 보고서)를 열었다.
    # checkup_result_id 에 본 결과.
    VIEW = "VIEW"
    # 목록을 파일로 내려받았다. detail 에 검색 조건과 줄 수.
    # 지금은 남기는 기능이 없고 앞 기록에만 있다.
    DOWNLOAD = "DOWNLOAD"
    # 감사로그(변경 기록·열람 기록)를 조회했다. detail 에 어느 기록인지와 검색 조건.
    LOG_VIEW = "LOG_VIEW"


class AccessReason(StrEnum):
    """관리자가 수검자 상세를 여는 사유 (기획 C30). 화면의 라디오 순서와 같다."""

    CUSTOMER_INQUIRY = "CUSTOMER_INQUIRY"
    ERROR_CHECK = "ERROR_CHECK"
    CORRECTION_REQUEST = "CORRECTION_REQUEST"
    # 기타. 상세 사유를 반드시 적는다.
    ETC = "ETC"
