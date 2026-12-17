"""CheckupResultUploadService 단위 테스트 — repository 를 mock 으로 바꿔 양식 모양만 본다."""

from io import BytesIO
from unittest.mock import AsyncMock

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.checkup_result_uploads.repository import CheckupResultUploadRepository
from app.checkup_result_uploads.service import (
    MAX_DATA_ROWS,
    SHEET_TITLE,
    CheckupResultUploadService,
)
from app.db.models import SmallCheckup


async def _template(*small_checkups: SmallCheckup) -> Worksheet:
    repository = AsyncMock(spec=CheckupResultUploadRepository)
    repository.find_result_input_small_checkups.return_value = list(small_checkups)
    content = await CheckupResultUploadService(repository).build_bulk_template()
    workbook = load_workbook(BytesIO(content))
    assert workbook.sheetnames == [SHEET_TITLE]
    sheet = workbook[SHEET_TITLE]
    assert isinstance(sheet, Worksheet)
    return sheet


def _small(code: str, name: str = "항목", unit: str = "") -> SmallCheckup:
    return SmallCheckup(code=code, name=name, unit=unit)


async def test_template_has_legacy_target_headers_in_row_3() -> None:
    sheet = await _template()

    assert [cell.value for cell in sheet[3]] == [
        "처리결과",
        "병원코드",
        "수검자명",
        "생년월일",
        "성별",
        "휴대폰번호",
        "정보제공동의 여부",
        "검진타입",
        "검진완료일",
    ]


async def test_template_puts_name_unit_code_in_rows_1_to_3() -> None:
    sheet = await _template(_small("CH131", "HDL 콜레스테롤", "mg/dL"), _small("CH1", "성별"))

    assert [sheet["J1"].value, sheet["J2"].value, sheet["J3"].value] == ["성별", None, "CH1"]
    assert [sheet["K1"].value, sheet["K2"].value, sheet["K3"].value] == [
        "HDL 콜레스테롤",
        "mg/dL",
        "CH131",
    ]


async def test_template_orders_summary_first_then_code_number() -> None:
    sheet = await _template(
        _small("CH100"), _small("CH10"), _small("XY1"), _small("CH673"), _small("CH2")
    )

    codes = [cell.value for cell in sheet[3]][9:]
    assert codes == ["CH673", "CH2", "CH10", "CH100", "XY1"]


async def test_template_has_no_example_row() -> None:
    sheet = await _template(_small("CH1"))

    assert sheet.max_row == 3


async def test_template_has_dropdowns_for_all_data_rows() -> None:
    sheet = await _template()

    last_row = 3 + MAX_DATA_ROWS
    validations = {
        str(validation.sqref): validation.formula1
        for validation in sheet.data_validations.dataValidation
    }
    assert validations == {
        f"E4:E{last_row}": '"M,F"',
        f"G4:G{last_row}": '"Y,N"',
        f"H4:H{last_row}": '"종합,국가,채용,특수,추가,안과"',
    }
