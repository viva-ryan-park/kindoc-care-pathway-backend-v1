import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.datavalidation import DataValidation
from starlette.concurrency import run_in_threadpool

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
    BulkTemplateColumn,
    BulkUploadResult,
    CheckupResultBulkUploadResponse,
    CheckupResultBulkUploadRow,
)
from app.checkup_results.schemas import CheckupResultValueData, WalkInCheckupResultData
from app.checkup_results.service import CheckupResultService
from app.core.exceptions import RequestError
from app.enums.checkup_results import CheckupType
from app.health_ages.service import HealthAgeService

# 시트 이름·행 배치. 처리결과 칸은 두지 않고(결과는 응답으로 준다) I열에 병원 소견을 둔다.
SHEET_TITLE = "검진결과지발송 업로드 양식"
NAME_ROW = 1
UNIT_ROW = 2
CODE_ROW = 3
FIRST_DATA_ROW = 4
# 한 파일에 받는 데이터 줄 수와 파일 크기
MAX_DATA_ROWS = 1_000
MAX_FILE_BYTES = 5 * 1024 * 1024
_XLSX_SUFFIX = ".xlsx"
# 결과 값은 J(10)열부터
FIRST_RESULT_COLUMN = 10
# 3행의 기본 칸 제목. 하나라도 제자리에 없으면 잘못된 양식이다.
_TARGET_HEADERS = (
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
GENDER_LABELS = {"M": 1, "F": 2}
CONSENT_LABELS = ("Y", "N")
# 개별 등록과 같게 검진 타입 6개를 받는다
CHECKUP_TYPE_LABELS = {
    "종합": CheckupType.TOTAL,
    "국가": CheckupType.NATIONAL,
    "채용": CheckupType.RECRUIT,
    "특수": CheckupType.SPECIAL,
    "추가": CheckupType.ADDITIONAL,
    "안과": CheckupType.OPHTHALMOLOGY,
}
_CODE_NUMBER = re.compile(r"CH(\d+)")
# 드롭다운을 거는 열 (D 성별, F 정보제공동의, G 검진타입)
_GENDER_COLUMN = "D"
_CONSENT_COLUMN = "F"
_CHECKUP_TYPE_COLUMN = "G"
_TARGET_COLUMN_COUNT = len(_TARGET_HEADERS)
# A~I 칸의 자리 (0부터)
(
    _CENTER_CODE,
    _NAME,
    _BIRTHDAY,
    _GENDER,
    _PHONE,
    _CONSENT,
    _CHECKUP_TYPE,
    _CHECKUP_DATE,
    _HOSPITAL_SUMMARY,
) = range(len(_TARGET_HEADERS))
# DB 칸 길이와 같게 둔다 (개별 등록 요청과 같음).
_TARGET_NAME_MAX_LENGTH = 50
_CENTER_CODE_MAX_LENGTH = 50
_PHONE_LENGTH = 11
_CONSENTED = "Y"
# 엑셀이 셀 안 줄바꿈을 저장하는 모양
_EXCEL_CARRIAGE_RETURN = "_x000D_"

# 줄 실패 사유. 개별 등록과 같은 검사는 그 오류 코드를 그대로 쓴다.
CENTER_CODE_INVALID = "CENTER_CODE_INVALID"
TARGET_NAME_INVALID = "TARGET_NAME_INVALID"
TARGET_BIRTHDAY_INVALID = "TARGET_BIRTHDAY_INVALID"
TARGET_GENDER_INVALID = "TARGET_GENDER_INVALID"
TARGET_PHONE_INVALID = "TARGET_PHONE_INVALID"
THIRD_PARTY_CONSENT_REQUIRED = "THIRD_PARTY_CONSENT_REQUIRED"
CHECKUP_TYPE_INVALID = "CHECKUP_TYPE_INVALID"
CHECKUP_DATE_INVALID = "CHECKUP_DATE_INVALID"
CHECKUP_RESULT_CELL_INVALID = "CHECKUP_RESULT_CELL_INVALID"
CHECKUP_RESULT_VALUE_EMPTY = "CHECKUP_RESULT_VALUE_EMPTY"


class CheckupResultUploadService:
    def __init__(
        self,
        repository: CheckupResultUploadRepository,
        checkup_result_service: CheckupResultService,
        ai_summary_service: AiSummaryService,
        health_age_service: HealthAgeService,
    ) -> None:
        self.repository = repository
        self.checkup_result_service = checkup_result_service
        self.ai_summary_service = ai_summary_service
        self.health_age_service = health_age_service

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

    async def upload_bulk(
        self,
        file_name: str | None,
        content: bytes,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> BulkUploadResult:
        """일괄 등록 파일을 줄마다 저장하고 줄별 결과를 돌려준다.

        한 줄이 실패해도 다음 줄로 넘어간다. 줄마다 따로 저장한다.
        저장한 줄은 응답한 뒤 AI 서버에 보낸다: 새 결과는 큐 등록, 덮어쓴 결과는 큐 재등록.

        - xlsx 가 아니거나 열 수 없음: BulkUploadFileTypeError (400)
        - 양식 시트가 없거나, 3행 기본 칸 제목이 제자리에 없거나, 3행 검사 코드가 DB 에
          없음: BulkUploadTemplateError (400). 이때는 아무 줄도 저장하지 않는다.
        - 5 MB 넘음: BulkUploadFileTooLargeError (400)
        - 데이터 1,000줄 넘음: BulkUploadTooManyRowsError (400)
        """
        if not (file_name or "").lower().endswith(_XLSX_SUFFIX):
            raise BulkUploadFileTypeError()
        if len(content) > MAX_FILE_BYTES:
            raise BulkUploadFileTooLargeError(details=[{"maxBytes": MAX_FILE_BYTES}])
        codes, sheet_rows = await run_in_threadpool(_read_sheet, content)
        unknown_codes = sorted(set(codes) - await self.repository.find_existing_codes(codes))
        if unknown_codes:
            raise BulkUploadTemplateError(details=[{"smallCheckupCodes": unknown_codes}])

        rows: list[CheckupResultBulkUploadRow] = []
        # 같은 결과가 파일에 여러 줄이면 한 번만 보낸다. 보낼 때는 마지막 줄까지 저장된 값이고,
        # 처음 줄이 새 등록이면 큐 등록이다 (요청 번호가 하나만 남게).
        saved_results: dict[int, BulkSavedResult] = {}
        for sheet_row in sheet_rows:
            row, saved = await self._upload_row(sheet_row, account, client)
            rows.append(row)
            if saved is not None:
                first = saved_results.setdefault(saved.checkup_result_id, saved)
                if saved.is_changed_before_confirm:
                    saved_results[saved.checkup_result_id] = replace(
                        first, is_changed_before_confirm=True
                    )
        failed_count = sum(1 for row in rows if row.status == "FAILED")
        response = CheckupResultBulkUploadResponse(
            success_count=len(rows) - failed_count, failed_count=failed_count, rows=rows
        )
        return BulkUploadResult(response=response, saved_results=list(saved_results.values()))

    async def request_ai_summaries(self, saved_results: list[BulkSavedResult]) -> None:
        """일괄 등록한 결과를 한 건씩 AI 서버에 보낸다. 응답한 뒤 백그라운드에서 부른다."""
        # 새 결과는 큐 등록, 덮어쓴 결과는 큐 재등록
        await self.ai_summary_service.request_summaries(
            [
                AiSummaryRequestData(
                    checkup_result_id=saved.checkup_result_id,
                    is_update=not saved.is_created,
                    is_changed_before_confirm=saved.is_changed_before_confirm,
                )
                for saved in saved_results
            ]
        )

    async def fill_health_ages(self, saved_results: list[BulkSavedResult]) -> None:
        """일괄 등록한 결과의 건강나이를 한 건씩 받는다. 응답한 뒤 백그라운드에서 부른다."""
        await self.health_age_service.fill_all_health_ages(
            [saved.checkup_result_id for saved in saved_results]
        )

    async def _upload_row(
        self, sheet_row: _SheetRow, account: CurrentAccount, client: ClientInfo
    ) -> tuple[CheckupResultBulkUploadRow, BulkSavedResult | None]:
        try:
            data = _walk_in_data(sheet_row)
            result = await self.checkup_result_service.save_bulk_checkup_result(
                data, account, client
            )
        except _RowError as error:
            return _failed_row(sheet_row.row, error.reason, error.small_checkup_codes), None
        except RequestError as error:
            # 개별 등록과 같은 검사의 실패. 오류 코드를 그대로 사유로 쓴다.
            failed = _failed_row(sheet_row.row, error.code, _small_checkup_codes(error.details))
            return failed, None
        row = CheckupResultBulkUploadRow(
            row=sheet_row.row, status="CREATED" if result.is_created else "UPDATED"
        )
        return row, BulkSavedResult(
            checkup_result_id=result.id,
            is_created=result.is_created,
            is_changed_before_confirm=result.is_changed_before_confirm,
        )


def _template_order(code: str) -> tuple[int, int, str]:
    """CH 뒤 숫자 순. 모양이 다른 코드는 맨 뒤에 코드 순 (CH673 도 다른 코드와 같다)."""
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


@dataclass(frozen=True)
class _ResultCell:
    code: str
    value: Any
    number_format: str


@dataclass(frozen=True)
class _SheetRow:
    row: int
    targets: tuple[Any, ...]
    results: tuple[_ResultCell, ...]


class _RowError(Exception):
    def __init__(self, reason: str, small_checkup_codes: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.small_checkup_codes = small_checkup_codes


def _read_sheet(content: bytes) -> tuple[list[str], list[_SheetRow]]:
    """3행의 검사 코드와 데이터 줄을 읽는다. 서식만 남은 빈 줄은 건너뛴다.

    3행 기본 칸 제목이 제자리에 없으면 BulkUploadTemplateError (details 에 어긋난 열).
    """
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except (InvalidFileException, BadZipFile, KeyError, ValueError, OSError) as error:
        raise BulkUploadFileTypeError() from error
    try:
        if SHEET_TITLE not in workbook.sheetnames:
            raise BulkUploadTemplateError()
        sheet = workbook[SHEET_TITLE]
        header = [
            cell.value
            for row in sheet.iter_rows(min_row=CODE_ROW, max_row=CODE_ROW)
            for cell in row
        ]
        _check_target_headers(header[:_TARGET_COLUMN_COUNT])
        codes = [_code(value) for value in header[_TARGET_COLUMN_COUNT:]]
        sheet_rows: list[_SheetRow] = []
        for row_number, cells in enumerate(
            sheet.iter_rows(min_row=FIRST_DATA_ROW), start=FIRST_DATA_ROW
        ):
            if all(cell.value is None for cell in cells):
                continue
            if len(sheet_rows) == MAX_DATA_ROWS:
                raise BulkUploadTooManyRowsError(details=[{"maxRows": MAX_DATA_ROWS}])
            targets = tuple(cell.value for cell in cells[:_TARGET_COLUMN_COUNT])
            results = tuple(
                _ResultCell(code=code, value=cell.value, number_format=cell.number_format)
                for code, cell in zip(codes, cells[_TARGET_COLUMN_COUNT:], strict=False)
                # 3행에 코드가 없거나 셀이 비면 건너뛴다
                if code is not None and cell.value not in (None, "")
            )
            padding = (None,) * (_TARGET_COLUMN_COUNT - len(targets))
            sheet_rows.append(_SheetRow(row=row_number, targets=targets + padding, results=results))
        return [code for code in dict.fromkeys(codes) if code is not None], sheet_rows
    finally:
        workbook.close()


def _check_target_headers(header: list[Any]) -> None:
    """3행 A~I 의 기본 칸 제목이 양식과 같은지 본다. 앞뒤 공백은 보지 않는다."""
    padded = header + [None] * (_TARGET_COLUMN_COUNT - len(header))
    columns = [
        get_column_letter(index)
        for index, (value, expected) in enumerate(zip(padded, _TARGET_HEADERS, strict=True), 1)
        if not isinstance(value, str) or value.strip() != expected
    ]
    if columns:
        raise BulkUploadTemplateError(details=[{"columns": columns}])


def _code(value: Any) -> str | None:
    """3행의 검사 코드. 비어 있으면 None (그 열은 읽지 않는다)."""
    if value is None or value == "":
        return None
    return value if isinstance(value, str) else str(value)


def _walk_in_data(sheet_row: _SheetRow) -> WalkInCheckupResultData:
    """엑셀 한 줄을 등록 입력으로 바꾼다."""
    targets = sheet_row.targets
    center_code = _text(targets[_CENTER_CODE], _CENTER_CODE_MAX_LENGTH, CENTER_CODE_INVALID)
    target_name = _text(targets[_NAME], _TARGET_NAME_MAX_LENGTH, TARGET_NAME_INVALID)
    target_birthday = _date(targets[_BIRTHDAY], TARGET_BIRTHDAY_INVALID)
    gender = targets[_GENDER]
    if not isinstance(gender, str) or gender not in GENDER_LABELS:
        raise _RowError(TARGET_GENDER_INVALID)
    target_phone = _phone(targets[_PHONE])
    if targets[_CONSENT] != _CONSENTED:
        raise _RowError(THIRD_PARTY_CONSENT_REQUIRED)
    checkup_type = targets[_CHECKUP_TYPE]
    if not isinstance(checkup_type, str) or checkup_type not in CHECKUP_TYPE_LABELS:
        raise _RowError(CHECKUP_TYPE_INVALID)
    checkup_date = _date(targets[_CHECKUP_DATE], CHECKUP_DATE_INVALID)
    values = tuple(_value(cell) for cell in sheet_row.results)
    if not values:
        raise _RowError(CHECKUP_RESULT_VALUE_EMPTY)
    return WalkInCheckupResultData(
        target_name=target_name,
        target_gender=GENDER_LABELS[gender],
        target_birthday=target_birthday,
        target_phone=target_phone,
        is_third_party=True,
        center_code=center_code,
        checkup_type=CHECKUP_TYPE_LABELS[checkup_type],
        checkup_date=checkup_date,
        values=values,
        hospital_summary=_hospital_summary(targets[_HOSPITAL_SUMMARY]),
    )


def _hospital_summary(value: Any) -> str | None:
    """병원 소견 칸. 앞뒤 공백을 지우고, 비어 있으면 None (그대로 둔다)."""
    if value is None:
        return None
    text = str(value).replace(_EXCEL_CARRIAGE_RETURN, "\n").strip()
    return text or None


def _text(value: Any, max_length: int, reason: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_length:
        raise _RowError(reason)
    return value.strip()


def _date(value: Any, reason: str) -> date:
    """`2024-01-01` 글자나 날짜 셀."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as error:
            raise _RowError(reason) from error
    raise _RowError(reason)


def _phone(value: Any) -> str:
    """숫자 11자리. 숫자 셀이라 앞의 0이 빠졌으면 붙인다."""
    # bool 은 int 의 하위 타입이라 먼저 거른다
    phone = f"0{value}" if isinstance(value, int) and not isinstance(value, bool) else value
    if not isinstance(phone, str) or not phone.isdigit() or len(phone) != _PHONE_LENGTH:
        raise _RowError(TARGET_PHONE_INVALID)
    return phone


def _value(cell: _ResultCell) -> CheckupResultValueData:
    try:
        text = _cell_text(cell.value, cell.number_format)
    except ValueError as error:
        raise _RowError(CHECKUP_RESULT_CELL_INVALID, [cell.code]) from error
    return CheckupResultValueData(
        small_checkup_code=cell.code, value=text.replace(_EXCEL_CARRIAGE_RETURN, "\n")
    )


def _cell_text(value: Any, number_format: str) -> str:
    """셀 값을 서식 반올림 없이 글자로 바꾼다. 지수 표기만 소수로 푼다.

    % 서식은 셀 값(0.5)과 화면 값(50%)이 달라
    어느 쪽인지 알 수 없어 받지 않는다. 날짜 셀도 받지 않는다.
    """
    if isinstance(value, str):
        return value
    # bool 은 int 의 하위 타입이라 숫자 판정보다 먼저 거른다
    if isinstance(value, bool) or not isinstance(value, int | float) or "%" in number_format:
        raise ValueError(number_format)
    if isinstance(value, int) or value.is_integer():
        return str(int(value))
    return format(Decimal(repr(value)), "f")


def _failed_row(
    row: int, reason: str, small_checkup_codes: list[str] | None
) -> CheckupResultBulkUploadRow:
    return CheckupResultBulkUploadRow(
        row=row, status="FAILED", reason=reason, small_checkup_codes=small_checkup_codes
    )


def _small_checkup_codes(details: list[dict[str, Any]] | None) -> list[str] | None:
    """개별 등록 오류의 details 에서 소분류 코드만 모은다. 없으면 None."""
    codes: list[str] = []
    for detail in details or []:
        codes.extend(detail.get("smallCheckupCodes", []))
        if code := detail.get("smallCheckupCode"):
            codes.append(code)
    return codes or None
