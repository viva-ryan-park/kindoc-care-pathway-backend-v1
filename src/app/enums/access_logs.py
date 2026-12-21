from enum import StrEnum


class AccessAction(StrEnum):
    """개인정보를 본 일 (기획 T30). 기능이 늘면 여기에 추가한다."""

    # 종합소견 목록을 검색했다. detail 에 검색 조건.
    SEARCH = "SEARCH"
    # 검진 결과 상세를 열었다. checkup_result_id 에 본 결과.
    VIEW = "VIEW"
    # 목록을 파일로 내려받았다. detail 에 검색 조건과 줄 수.
    DOWNLOAD = "DOWNLOAD"
