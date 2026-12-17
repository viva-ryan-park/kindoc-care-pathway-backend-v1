import re
from io import BytesIO

from openpyxl import Workbook
from openpyxl.worksheet.datavalidation import DataValidation
from starlette.concurrency import run_in_threadpool

from app.checkup_result_uploads.repository import CheckupResultUploadRepository
from app.checkup_result_uploads.schemas import BulkTemplateColumn
from app.enums.checkup_results import CheckupType

# 시트 이름·행 배치·A~I 칸은 기존 양식과 같다. 그래야 병원이 가진 예전 양식도 올릴 수 있다.
SHEET_TITLE = "검진결과지발송 업로드 양식"
NAME_ROW = 1
UNIT_ROW = 2
CODE_ROW = 3
FIRST_DATA_ROW = 4
# 한 파일에 받는 데이터 줄 수 (2026-12-17 결정)
MAX_DATA_ROWS = 1_000
# 결과 값은 J(10)열부터
FIRST_RESULT_COLUMN = 10
_TARGET_HEADERS = (
    "처리결과",
    "병원코드",
    "수검자명",
    "생년월일",
    "성별",
    "휴대폰번호",
    "정보제공동의 여부",
    "검진타입",
    "검진완료일",
)
GENDER_LABELS = {"M": 1, "F": 2}
CONSENT_LABELS = ("Y", "N")
# 기존은 종합·채용만 받았으나 개별 등록과 같게 6개를 받는다 (2026-12-17 결정)
CHECKUP_TYPE_LABELS = {
    "종합": CheckupType.TOTAL,
    "국가": CheckupType.NATIONAL,
    "채용": CheckupType.RECRUIT,
    "특수": CheckupType.SPECIAL,
    "추가": CheckupType.ADDITIONAL,
    "안과": CheckupType.OPHTHALMOLOGY,
}
# 종합소견은 기존 양식처럼 결과 값 맨 앞(J열)에 둔다
_SUMMARY_CHECKUP_CODE = "CH673"
_CODE_NUMBER = re.compile(r"CH(\d+)")
# 드롭다운을 거는 열 (E 성별, G 정보제공동의, H 검진타입)
_GENDER_COLUMN = "E"
_CONSENT_COLUMN = "G"
_CHECKUP_TYPE_COLUMN = "H"


class CheckupResultUploadService:
    def __init__(self, repository: CheckupResultUploadRepository) -> None:
        self.repository = repository

    async def build_bulk_template(self) -> bytes:
        """지금 DB 의 결과 입력 항목으로 일괄 등록 양식(xlsx)을 만든다. 예시 줄은 넣지 않는다."""
        small_checkups = await self.repository.find_result_input_small_checkups()
        columns = sorted(
            (
                BulkTemplateColumn(code=item.code, name=item.name, unit=item.unit)
                for item in small_checkups
            ),
            key=lambda column: _template_order(column.code),
        )
        # openpyxl 은 블로킹 라이브러리라 스레드에서 돌린다 (conventions §10)
        return await run_in_threadpool(_build_template, columns)


def _template_order(code: str) -> tuple[int, int, str]:
    """CH673 맨 앞, 그다음 CH 뒤 숫자 순 (기존 양식과 같음). 모양이 다른 코드는 맨 뒤에 코드 순."""
    if code == _SUMMARY_CHECKUP_CODE:
        return (0, 0, code)
    if match := _CODE_NUMBER.fullmatch(code):
        return (1, int(match.group(1)), code)
    return (2, 0, code)


def _build_template(columns: list[BulkTemplateColumn]) -> bytes:
    workbook = Workbook()
    # 새 Workbook 에 붙어 오는 빈 시트를 지우고 양식 시트 하나만 둔다
    workbook.remove(workbook.worksheets[0])
    sheet = workbook.create_sheet(SHEET_TITLE)

    for index, header in enumerate(_TARGET_HEADERS, start=1):
        sheet.cell(row=CODE_ROW, column=index, value=header)
    for index, column in enumerate(columns, start=FIRST_RESULT_COLUMN):
        sheet.cell(row=NAME_ROW, column=index, value=column.name)
        sheet.cell(row=UNIT_ROW, column=index, value=column.unit or None)
        sheet.cell(row=CODE_ROW, column=index, value=column.code)

    last_data_row = FIRST_DATA_ROW + MAX_DATA_ROWS - 1
    for column_letter, labels in (
        (_GENDER_COLUMN, tuple(GENDER_LABELS)),
        (_CONSENT_COLUMN, CONSENT_LABELS),
        (_CHECKUP_TYPE_COLUMN, tuple(CHECKUP_TYPE_LABELS)),
    ):
        validation = DataValidation(type="list", formula1=f'"{",".join(labels)}"')
        validation.add(f"{column_letter}{FIRST_DATA_ROW}:{column_letter}{last_data_row}")
        sheet.add_data_validation(validation)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
