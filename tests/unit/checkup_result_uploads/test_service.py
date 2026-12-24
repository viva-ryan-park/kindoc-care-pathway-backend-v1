"""CheckupResultUploadService 단위 테스트 — repository 를 mock 으로 바꿔 양식 모양만 본다."""

from datetime import date, datetime
from io import BytesIO
from typing import Any
from unittest.mock import AsyncMock

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet
from pytest_mock import MockerFixture

from app.ai_summaries.schemas import AiSummaryRequestData
from app.ai_summaries.service import AiSummaryService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_result_uploads.exceptions import (
    BulkUploadFileTooLargeError,
    BulkUploadFileTypeError,
    BulkUploadTemplateError,
    BulkUploadTooManyRowsError,
)
from app.checkup_result_uploads.repository import CheckupResultUploadRepository
from app.checkup_result_uploads.schemas import (
    BulkSavedResult,
    CheckupResultBulkUploadResponse,
    CheckupResultBulkUploadRow,
)
from app.checkup_result_uploads.service import (
    MAX_DATA_ROWS,
    MAX_FILE_BYTES,
    SHEET_TITLE,
    CheckupResultUploadService,
)
from app.checkup_results.exceptions import CheckupResultValueEmptyError
from app.checkup_results.schemas import (
    CheckupResultSaveResult,
    CheckupResultValueData,
    WalkInCheckupResultData,
)
from app.checkup_results.service import CheckupResultService
from app.core.exceptions import BusinessRuleError, ConflictError, RequestError
from app.db.models import SmallCheckup
from app.enums.accounts import AccountRole
from app.enums.checkup_results import CheckupType
from app.health_ages.service import HealthAgeService

_ACCOUNT = CurrentAccount(
    id=2,
    user_key="0b8f5c1e-3f6a-4d2b-9c7e-1a2b3c4d5e6f",
    name="이담당",
    account_role=AccountRole.USER,
    center_id=7,
    is_account_manager=False,
    is_password_change_required=False,
    is_totp_registered=False,
    is_totp_setup_required=False,
)
_CLIENT = ClientInfo(ip_address="203.0.113.5", user_agent="Chrome/1")
_ROW = ["H00007", "홍길동", "1980-01-02", "M", "01012345678", "Y", "채용", "2026-12-01", None]
_HEADERS = (
    "병원코드",
    "수검자명",
    "생년월일",
    "성별",
    "휴대폰번호",
    "정보제공동의 여부",
    "검진타입",
    "검진완료일",
    "병원 소견",
)


async def _template(*small_checkups: SmallCheckup) -> Worksheet:
    repository = AsyncMock(spec=CheckupResultUploadRepository)
    repository.find_result_input_small_checkups.return_value = list(small_checkups)
    checkup_result_service = AsyncMock(spec=CheckupResultService)
    content = await CheckupResultUploadService(
        repository,
        checkup_result_service,
        AsyncMock(spec=AiSummaryService),
        AsyncMock(spec=HealthAgeService),
    ).build_bulk_template()
    workbook = load_workbook(BytesIO(content))
    assert workbook.sheetnames == [SHEET_TITLE]
    sheet = workbook[SHEET_TITLE]
    assert isinstance(sheet, Worksheet)
    return sheet


def _small(code: str, name: str = "항목", unit: str = "") -> SmallCheckup:
    return SmallCheckup(code=code, name=name, unit=unit)


async def test_template_has_target_headers_in_row_3() -> None:
    # 처리결과 칸은 없다
    sheet = await _template()

    assert tuple(cell.value for cell in sheet[3]) == _HEADERS


async def test_template_puts_name_unit_code_in_rows_1_to_3() -> None:
    sheet = await _template(_small("CH131", "HDL 콜레스테롤", "mg/dL"), _small("CH1", "성별"))

    assert [sheet["J1"].value, sheet["J2"].value, sheet["J3"].value] == ["성별", None, "CH1"]
    assert [sheet["K1"].value, sheet["K2"].value, sheet["K3"].value] == [
        "HDL 콜레스테롤",
        "mg/dL",
        "CH131",
    ]


async def test_template_orders_by_code_number_including_ch673() -> None:
    # CH673 도 다른 검사와 같이 번호 순이다
    sheet = await _template(
        _small("CH100"), _small("CH10"), _small("XY1"), _small("CH673"), _small("CH2")
    )

    codes = [cell.value for cell in sheet[3]][9:]
    assert codes == ["CH2", "CH10", "CH100", "CH673", "XY1"]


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
        f"D4:D{last_row}": '"M,F"',
        f"F4:F{last_row}": '"Y,N"',
        f"G4:G{last_row}": '"종합,국가,채용,특수,추가,안과"',
    }


@pytest.fixture
def checkup_result_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultService, instance=True)
    mock.save_bulk_checkup_result.return_value = CheckupResultSaveResult(id=10, is_created=True)
    return mock


@pytest.fixture
def ai_summary_service(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(AiSummaryService, instance=True)
    return mock


@pytest.fixture
def service(
    repository: AsyncMock, checkup_result_service: AsyncMock, ai_summary_service: AsyncMock
) -> CheckupResultUploadService:
    return CheckupResultUploadService(
        repository,
        checkup_result_service,
        ai_summary_service,
        AsyncMock(spec=HealthAgeService),
    )


@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultUploadRepository, instance=True)
    # 3행 코드는 모두 DB 에 있다고 본다
    mock.find_existing_codes.side_effect = lambda codes: set(codes)
    return mock


def _xlsx(
    *rows: list[Any] | None,
    codes: tuple[Any, ...] = ("CH131",),
    sheet_title: str = SHEET_TITLE,
    number_formats: dict[str, str] | None = None,
    headers: tuple[Any, ...] = _HEADERS,
) -> bytes:
    """양식 모양의 파일. None 줄은 비워 둔다."""
    workbook = Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = sheet_title
    for column, header in enumerate(headers, start=1):
        sheet.cell(row=3, column=column, value=header)
    for column, code in enumerate(codes, start=10):
        sheet.cell(row=3, column=column, value=code)
    for row_number, row in enumerate(rows, start=4):
        for column, value in enumerate(row or [], start=1):
            sheet.cell(row=row_number, column=column, value=value)
    for coordinate, number_format in (number_formats or {}).items():
        sheet[coordinate].number_format = number_format
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _excel_datetime(text: str) -> datetime:
    """엑셀 날짜 셀은 시간대 없는 datetime 으로 읽힌다."""
    return datetime.fromisoformat(text)


def _row(*results: Any, **targets: Any) -> list[Any]:
    row = list(_ROW)
    names = [
        "center",
        "name",
        "birthday",
        "gender",
        "phone",
        "consent",
        "type",
        "date",
        "hospital",
    ]
    for name, value in targets.items():
        row[names.index(name)] = value
    return row + list(results)


async def _upload(
    service: CheckupResultUploadService, content: bytes, file_name: str = "결과.xlsx"
) -> CheckupResultBulkUploadResponse:
    result = await service.upload_bulk(file_name, content, _ACCOUNT, _CLIENT)
    return result.response


def _saved_data(checkup_result_service: AsyncMock) -> WalkInCheckupResultData:
    data: WalkInCheckupResultData = checkup_result_service.save_bulk_checkup_result.await_args.args[
        0
    ]
    return data


async def test_upload_bulk_saves_row_and_returns_created(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    response = await _upload(service, _xlsx(_row("55")))

    assert response == CheckupResultBulkUploadResponse(
        success_count=1,
        failed_count=0,
        rows=[CheckupResultBulkUploadRow(row=4, status="CREATED")],
    )
    checkup_result_service.save_bulk_checkup_result.assert_awaited_once_with(
        WalkInCheckupResultData(
            target_name="홍길동",
            target_gender=1,
            target_birthday=date(1980, 1, 2),
            target_phone="01012345678",
            is_third_party=True,
            center_code="H00007",
            checkup_type=CheckupType.RECRUIT,
            checkup_date=date(2026, 12, 1),
            values=(CheckupResultValueData(small_checkup_code="CH131", value="55"),),
        ),
        _ACCOUNT,
        _CLIENT,
    )


async def test_upload_bulk_existing_result_returns_updated(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    checkup_result_service.save_bulk_checkup_result.return_value = CheckupResultSaveResult(
        id=10, is_created=False
    )

    response = await _upload(service, _xlsx(_row("55")))

    assert response.rows == [CheckupResultBulkUploadRow(row=4, status="UPDATED")]


async def test_upload_bulk_skips_empty_rows_and_keeps_row_numbers(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    response = await _upload(service, _xlsx(_row("55"), None, _row("60", name="김철수")))

    assert [row.row for row in response.rows] == [4, 6]
    assert checkup_result_service.save_bulk_checkup_result.await_count == 2


async def test_upload_bulk_reads_cell_types_like_legacy(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    content = _xlsx(
        _row(
            35.0,
            0.00001,
            "줄_x000D_바꿈",
            None,
            "무시",
            birthday=_excel_datetime("1980-01-02"),
            phone=1012345678,
            date=_excel_datetime("2026-12-01"),
        ),
        codes=("CH131", "CH2", "CH3", "CH4", None),
    )

    await _upload(service, content)

    data = _saved_data(checkup_result_service)
    assert data.target_birthday == date(1980, 1, 2)
    assert data.target_phone == "01012345678"
    assert data.checkup_date == date(2026, 12, 1)
    assert data.values == (
        CheckupResultValueData(small_checkup_code="CH131", value="35"),
        CheckupResultValueData(small_checkup_code="CH2", value="0.00001"),
        CheckupResultValueData(small_checkup_code="CH3", value="줄\n바꿈"),
    )


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("  위염 의심_x000D_재검 ", "위염 의심\n재검"),
        (35, "35"),
        (None, None),
        ("   ", None),
    ],
)
async def test_upload_bulk_reads_hospital_summary_from_column_j(
    service: CheckupResultUploadService,
    checkup_result_service: AsyncMock,
    cell: Any,
    expected: str | None,
) -> None:
    await _upload(service, _xlsx(_row("55", hospital=cell)))

    data = _saved_data(checkup_result_service)
    assert data.hospital_summary == expected
    assert data.values == (CheckupResultValueData(small_checkup_code="CH131", value="55"),)


async def test_upload_bulk_saves_ch673_as_result_value(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    # CH673 은 다른 검사와 같은 결과 값이다
    await _upload(service, _xlsx(_row("55", "이상 소견 없음"), codes=("CH131", "CH673")))

    data = _saved_data(checkup_result_service)
    assert data.values == (
        CheckupResultValueData(small_checkup_code="CH131", value="55"),
        CheckupResultValueData(small_checkup_code="CH673", value="이상 소견 없음"),
    )
    assert data.hospital_summary is None


async def test_upload_bulk_accepts_all_six_checkup_types(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    labels = ["종합", "국가", "채용", "특수", "추가", "안과"]

    await _upload(service, _xlsx(*[_row("55", type=label) for label in labels]))

    saved = [
        call.args[0].checkup_type
        for call in checkup_result_service.save_bulk_checkup_result.await_args_list
    ]
    assert saved == list(CheckupType)


@pytest.mark.parametrize(
    ("targets", "reason"),
    [
        ({"center": None}, "CENTER_CODE_INVALID"),
        ({"center": "  "}, "CENTER_CODE_INVALID"),
        ({"center": "H" * 51}, "CENTER_CODE_INVALID"),
        ({"name": None}, "TARGET_NAME_INVALID"),
        ({"name": "가" * 51}, "TARGET_NAME_INVALID"),
        ({"birthday": "1980/01/02"}, "TARGET_BIRTHDAY_INVALID"),
        ({"birthday": 19800102}, "TARGET_BIRTHDAY_INVALID"),
        ({"gender": "남"}, "TARGET_GENDER_INVALID"),
        ({"phone": "0101234567"}, "TARGET_PHONE_INVALID"),
        ({"phone": "010-1234-5678"}, "TARGET_PHONE_INVALID"),
        ({"consent": "N"}, "THIRD_PARTY_CONSENT_REQUIRED"),
        ({"consent": None}, "THIRD_PARTY_CONSENT_REQUIRED"),
        ({"type": "건강"}, "CHECKUP_TYPE_INVALID"),
        ({"date": "어제"}, "CHECKUP_DATE_INVALID"),
        ({"date": None}, "CHECKUP_DATE_INVALID"),
    ],
)
async def test_upload_bulk_invalid_target_cell_fails_row(
    service: CheckupResultUploadService,
    checkup_result_service: AsyncMock,
    targets: dict[str, Any],
    reason: str,
) -> None:
    response = await _upload(service, _xlsx(_row("55", **targets)))

    assert response == CheckupResultBulkUploadResponse(
        success_count=0,
        failed_count=1,
        rows=[CheckupResultBulkUploadRow(row=4, status="FAILED", reason=reason)],
    )
    checkup_result_service.save_bulk_checkup_result.assert_not_awaited()


async def test_upload_bulk_strips_center_code_and_name(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    await _upload(service, _xlsx(_row("55", center=" H00007 ", name=" 홍길동 ")))

    data = _saved_data(checkup_result_service)
    assert (data.center_code, data.target_name) == ("H00007", "홍길동")


@pytest.mark.parametrize(
    ("value", "number_format"),
    [(0.5, "0%"), (_excel_datetime("2026-01-01"), "yyyy-mm-dd"), (True, "General")],
)
async def test_upload_bulk_unsupported_result_cell_fails_row_with_code(
    service: CheckupResultUploadService,
    checkup_result_service: AsyncMock,
    value: Any,
    number_format: str,
) -> None:
    content = _xlsx(_row("55", value), codes=("CH131", "CH2"), number_formats={"K4": number_format})

    response = await _upload(service, content)

    assert response.rows == [
        CheckupResultBulkUploadRow(
            row=4,
            status="FAILED",
            reason="CHECKUP_RESULT_CELL_INVALID",
            small_checkup_codes=["CH2"],
        )
    ]
    checkup_result_service.save_bulk_checkup_result.assert_not_awaited()


async def test_upload_bulk_row_without_values_fails_with_value_empty(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    response = await _upload(service, _xlsx(_row()))

    assert response.rows[0].reason == "CHECKUP_RESULT_VALUE_EMPTY"
    checkup_result_service.save_bulk_checkup_result.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "codes"),
    [
        (
            BusinessRuleError(details=[{"smallCheckupCodes": ["CH9", "CH8"]}]),
            ["CH9", "CH8"],
        ),
        (
            BusinessRuleError(details=[{"smallCheckupCode": "CH131", "valueType": "INT"}]),
            ["CH131"],
        ),
        (ConflictError(details=[{"checkupResultId": 10}]), None),
        (ConflictError(), None),
    ],
)
async def test_upload_bulk_shared_check_failure_fails_row_and_continues(
    service: CheckupResultUploadService,
    checkup_result_service: AsyncMock,
    error: RequestError,
    codes: list[str] | None,
) -> None:
    checkup_result_service.save_bulk_checkup_result.side_effect = [
        error,
        CheckupResultSaveResult(id=11, is_created=True),
    ]

    response = await _upload(service, _xlsx(_row("55"), _row("60")))

    assert response == CheckupResultBulkUploadResponse(
        success_count=1,
        failed_count=1,
        rows=[
            CheckupResultBulkUploadRow(
                row=4,
                status="FAILED",
                reason=error.code,
                small_checkup_codes=codes,
            ),
            CheckupResultBulkUploadRow(row=5, status="CREATED"),
        ],
    )


async def test_upload_bulk_no_data_rows_returns_zero(
    service: CheckupResultUploadService,
) -> None:
    response = await _upload(service, _xlsx())

    assert response == CheckupResultBulkUploadResponse(success_count=0, failed_count=0, rows=[])


@pytest.mark.parametrize("file_name", ["결과.xls", "결과.csv", None])
async def test_upload_bulk_not_xlsx_name_raises_file_type(
    service: CheckupResultUploadService, file_name: str | None
) -> None:
    with pytest.raises(BulkUploadFileTypeError):
        await service.upload_bulk(file_name, _xlsx(_row("55")), _ACCOUNT, _CLIENT)


async def test_upload_bulk_upper_case_suffix_is_accepted(
    service: CheckupResultUploadService,
) -> None:
    response = await _upload(service, _xlsx(_row("55")), file_name="결과.XLSX")

    assert response.success_count == 1


async def test_upload_bulk_broken_file_raises_file_type(
    service: CheckupResultUploadService,
) -> None:
    with pytest.raises(BulkUploadFileTypeError):
        await _upload(service, b"not a zip file")


async def test_upload_bulk_other_sheet_raises_template(
    service: CheckupResultUploadService,
) -> None:
    with pytest.raises(BulkUploadTemplateError):
        await _upload(service, _xlsx(_row("55"), sheet_title="Sheet1"))


@pytest.mark.parametrize(
    ("headers", "columns"),
    [
        (("처리결과", *_HEADERS), ["A", "B", "C", "D", "E", "F", "G", "H", "I"]),
        (_HEADERS[:8], ["I"]),
        (("병원코드", "수검자명 ", *_HEADERS[2:4], "휴대폰", *_HEADERS[5:]), ["E"]),
    ],
)
async def test_upload_bulk_wrong_target_headers_raises_template_without_saving(
    service: CheckupResultUploadService,
    checkup_result_service: AsyncMock,
    headers: tuple[str, ...],
    columns: list[str],
) -> None:
    # 기본 칸 제목이 제자리에 없으면 잘못된 양식이다. 앞뒤 공백은 보지 않는다
    with pytest.raises(BulkUploadTemplateError) as raised:
        await _upload(service, _xlsx(_row("55"), headers=headers))

    assert raised.value.details == [{"columns": columns}]
    checkup_result_service.save_bulk_checkup_result.assert_not_awaited()


async def test_upload_bulk_unknown_code_raises_template_without_saving(
    service: CheckupResultUploadService,
    repository: AsyncMock,
    checkup_result_service: AsyncMock,
) -> None:
    # 3행 코드가 DB 에 없으면 값이 비어 있어도 잘못된 양식이다
    repository.find_existing_codes.side_effect = None
    repository.find_existing_codes.return_value = {"CH131"}

    with pytest.raises(BulkUploadTemplateError) as raised:
        await _upload(
            service, _xlsx(_row("55"), codes=("CH131", "CH999", None, 503, "CH131", "CH 1"))
        )

    repository.find_existing_codes.assert_awaited_once_with(["CH131", "CH999", "503", "CH 1"])
    assert raised.value.details == [{"smallCheckupCodes": ["503", "CH 1", "CH999"]}]
    checkup_result_service.save_bulk_checkup_result.assert_not_awaited()


async def test_upload_bulk_too_large_raises_before_reading(
    service: CheckupResultUploadService,
) -> None:
    with pytest.raises(BulkUploadFileTooLargeError) as raised:
        await _upload(service, b"0" * (MAX_FILE_BYTES + 1))

    assert raised.value.details == [{"maxBytes": MAX_FILE_BYTES}]


async def test_upload_bulk_max_rows_is_accepted(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    response = await _upload(service, _xlsx(*[_row("55")] * MAX_DATA_ROWS))

    assert response.success_count == MAX_DATA_ROWS


async def test_upload_bulk_too_many_rows_raises_without_saving(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    with pytest.raises(BulkUploadTooManyRowsError) as raised:
        await _upload(service, _xlsx(*[_row("55")] * (MAX_DATA_ROWS + 1)))

    assert raised.value.details == [{"maxRows": MAX_DATA_ROWS}]
    checkup_result_service.save_bulk_checkup_result.assert_not_awaited()


async def test_upload_bulk_returns_each_saved_result_once(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    checkup_result_service.save_bulk_checkup_result.side_effect = [
        CheckupResultSaveResult(id=10, is_created=True),
        CheckupResultSaveResult(id=11, is_created=False),
        CheckupResultSaveResult(id=10, is_created=False),
    ]

    result = await service.upload_bulk(
        "결과.xlsx",
        _xlsx(_row("55"), _row("60", name="김철수"), _row("65")),
        _ACCOUNT,
        _CLIENT,
    )

    # 같은 결과는 처음 줄 기준으로 한 번만 남긴다
    assert result.saved_results == [
        BulkSavedResult(checkup_result_id=10, is_created=True),
        BulkSavedResult(checkup_result_id=11, is_created=False),
    ]


async def test_upload_bulk_failed_row_is_not_sent(
    service: CheckupResultUploadService, checkup_result_service: AsyncMock
) -> None:
    checkup_result_service.save_bulk_checkup_result.side_effect = CheckupResultValueEmptyError()

    result = await service.upload_bulk("결과.xlsx", _xlsx(_row("55")), _ACCOUNT, _CLIENT)

    assert result.saved_results == []


async def test_request_ai_summaries_new_enqueues_overwritten_re_enqueues(
    service: CheckupResultUploadService, ai_summary_service: AsyncMock
) -> None:
    await service.request_ai_summaries(
        [
            BulkSavedResult(checkup_result_id=10, is_created=True),
            BulkSavedResult(checkup_result_id=11, is_created=False),
        ]
    )

    ai_summary_service.request_summaries.assert_awaited_once_with(
        [
            AiSummaryRequestData(checkup_result_id=10, is_update=False),
            AiSummaryRequestData(checkup_result_id=11, is_update=True),
        ]
    )
