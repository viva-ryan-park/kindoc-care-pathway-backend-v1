from dataclasses import dataclass


@dataclass(frozen=True)
class BulkTemplateColumn:
    """일괄 등록 양식의 결과 값 칸 하나. 1행 이름, 2행 단위, 3행 코드."""

    code: str
    name: str
    unit: str
