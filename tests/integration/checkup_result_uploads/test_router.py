"""검진 결과 일괄 등록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from datetime import UTC, date, datetime
from io import BytesIO
from typing import Any
from urllib.parse import quote

import pytest
from httpx import AsyncClient
from openpyxl import Workbook, load_workbook
from pytest_mock import MockerFixture

from app.checkup_result_uploads.service import SHEET_TITLE
from app.db.models import (
    Account,
    AuditLog,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultHealthAge,
    CheckupResultSummary,
)
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction
from app.enums.checkup_centers import CenterAccessScope
from app.enums.checkup_items import SmallCheckupValueType
from app.enums.checkup_results import (
    CheckupType,
    DispatchStateType,
    EvaluationState,
    SendState,
    SummaryKind,
)
from app.integrations.innerpink.client import InnerpinkClient
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_center_group, create_checkup_center
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria
from tests.integration.conftest import (
    FakeHealthAge,
    FakeInnerpink,
    health_age,
    miss_duplicate_lookup_once,
)
from tests.logins import post_login

_TEMPLATE_URL = "/api/v1/checkup-results/bulk-template"
_UPLOAD_URL = "/api/v1/checkup-results/bulk"
_SINGLE_URL = "/api/v1/checkup-results"
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# 2026-12-01 0시 KST
_CHECKUP_DATE = datetime(2026, 11, 30, 15, tzinfo=UTC)
_OLD_EDITED_AT = datetime(2026, 1, 1, tzinfo=UTC)


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _send_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    """추적관찰 보고서 발송 상태 이력 (상태, 바꾼 계정). 남긴 순서."""
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.SEND
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def _evaluation_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    """유소견 상태 이력 (상태, 바꾼 계정). 남긴 순서."""
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


async def test_download_bulk_template_returns_xlsx_with_input_items(
    client: AsyncClient,
) -> None:
    headers = await _headers(client, await create_account(account_role=AccountRole.ADMIN))
    await create_small_checkup(code="CH131", name="HDL 콜레스테롤", unit="mg/dL")
    await create_small_checkup(code="CH673", name="종합소견")
    await create_small_checkup(code="CH232", is_active=False)
    await create_small_checkup(code="CH240", is_result_use=False)

    response = await client.get(_TEMPLATE_URL, headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.headers["content-disposition"] == (
        'attachment; filename="checkup_result_bulk_template.xlsx"; '
        f"filename*=UTF-8''{quote('검진결과_대상자_일괄등록.xlsx')}"
    )
    sheet = load_workbook(BytesIO(response.content))[SHEET_TITLE]
    assert [cell.value for cell in sheet[3]] == [*_HEADERS, "CH131", "CH673"]
    assert [sheet["J1"].value, sheet["J2"].value] == ["HDL 콜레스테롤", "mg/dL"]


async def test_download_bulk_template_hospital_user_returns_200(client: AsyncClient) -> None:
    center = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)

    response = await client.get(_TEMPLATE_URL, headers=await _headers(client, account))

    assert response.status_code == 200


async def test_download_bulk_template_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_TEMPLATE_URL)

    assert response.status_code == 401


_HEADERS = [
    "병원코드",
    "수검자명",
    "생년월일",
    "성별",
    "휴대폰번호",
    "정보제공동의 여부",
    "검진타입",
    "검진완료일",
    "병원 소견",
]


def _xlsx(
    *rows: list[Any], codes: tuple[str, ...] = ("CH131",), headers: list[str] = _HEADERS
) -> bytes:
    workbook = Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = SHEET_TITLE
    for column, header in enumerate(headers, start=1):
        sheet.cell(row=3, column=column, value=header)
    for column, code in enumerate(codes, start=10):
        sheet.cell(row=3, column=column, value=code)
    for row_number, row in enumerate(rows, start=4):
        for column, value in enumerate(row, start=1):
            sheet.cell(row=row_number, column=column, value=value)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _row(
    center_code: str,
    *results: Any,
    name: str = "홍길동",
    type_label: str = "종합",
    hospital: str | None = None,
) -> list[Any]:
    return [
        center_code,
        name,
        "1980-01-02",
        "M",
        "01012345678",
        "Y",
        type_label,
        "2026-12-01",
        hospital,
        *results,
    ]


async def _upload(
    client: AsyncClient, headers: dict[str, str], content: bytes, file_name: str = "결과.xlsx"
) -> dict[str, Any]:
    response = await client.post(
        _UPLOAD_URL, headers=headers, files={"file": (file_name, content, _XLSX)}
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()["data"]
    return data


async def _given_hdl() -> None:
    await create_small_checkup(code="CH131", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL)


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return await _headers(client, await create_account(account_role=AccountRole.ADMIN))


async def _single_create(
    client: AsyncClient,
    headers: dict[str, str],
    center: CheckupCenter,
    hospital: str | None = None,
) -> int:
    response = await client.post(
        _SINGLE_URL,
        headers=headers,
        json={
            "targetName": "홍길동",
            "targetGender": 1,
            "targetBirthday": "1980-01-02",
            "targetPhone": "01012345678",
            "isThirdParty": True,
            "centerCode": center.code,
            "checkupType": "TOTAL",
            "checkupDate": "2026-12-01",
            "details": [{"smallCheckupCode": "CH131", "value": "35"}],
            "hospitalSummary": hospital,
        },
    )
    assert response.status_code == 201, response.text
    checkup_result_id: int = response.json()["data"]["id"]
    return checkup_result_id


async def test_upload_bulk_creates_rows_and_records_audit(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    headers = await _headers(client, admin)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()

    data = await _upload(
        client,
        headers,
        _xlsx(_row("H00007", 55, hospital="이상 소견 없음"), _row("H00007", 60, name="김철수")),
    )

    assert data == {
        "successCount": 2,
        "failedCount": 0,
        "rows": [
            {"row": 4, "status": "CREATED", "reason": None, "smallCheckupCodes": None},
            {"row": 5, "status": "CREATED", "reason": None, "smallCheckupCodes": None},
        ],
    }
    results = await CheckupResult.filter(center_id=center.id).order_by("id")
    assert [(result.target_name, result.checkup_date) for result in results] == [
        ("홍길동", _CHECKUP_DATE),
        ("김철수", _CHECKUP_DATE),
    ]
    details = await CheckupResultDetail.filter(checkup_result_id=results[0].id)
    assert [detail.value for detail in details] == ["55"]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=results[0].id)
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [(item.summary, item.status, item.account_id) for item in summaries] == [
        ("이상 소견 없음", SummaryKind.HUMAN_PRIMARY, admin.id)
    ]
    # 응답한 뒤 백그라운드에서 한 건씩 큐 등록을 보낸다
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING
    assert await _send_logs(dispatch.id) == [("AVAILABLE", admin.id)]
    assert innerpink.paths() == ["/queue/enqueue", "/queue/enqueue"]
    logs = await AuditLog.filter(action=AuditAction.CHECKUP_RESULT_CREATED).order_by("id")
    assert [log.target_id for log in logs] == [str(result.id) for result in results]
    assert logs[0].after_value is not None
    assert logs[0].after_value["source"] == "BULK"


async def test_upload_bulk_existing_result_overwrites_values_and_state(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    first_admin = await create_account(account_role=AccountRole.ADMIN)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    checkup_result_id = await _single_create(client, await _headers(client, first_admin), center)
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result_id).update(
        evaluation_state=EvaluationState.AI_SUCCESS, last_edited_at=_OLD_EDITED_AT
    )
    uploader = await create_account(account_role=AccountRole.ADMIN)

    data = await _upload(
        client,
        await _headers(client, uploader),
        _xlsx(_row("H00007", 70, hospital="새 소견", type_label="채용")),
    )

    assert data["rows"][0]["status"] == "UPDATED"
    assert await CheckupResult.filter(center_id=center.id).count() == 1
    result = await CheckupResult.get(id=checkup_result_id)
    assert result.checkup_type == CheckupType.RECRUIT
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert [detail.value for detail in details] == ["70"]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    # 덮어쓴 결과는 큐 재등록을 보낸다
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING
    assert innerpink.paths()[-1] == "/queue/re-enqueue"
    assert dispatch.account_id == uploader.id
    assert dispatch.last_edited_at > _OLD_EDITED_AT
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [(item.summary, item.account_id) for item in summaries] == [("새 소견", uploader.id)]
    # 덮어쓰기는 발송 이력에 남기지 않는다. 등록할 때 남은 한 줄뿐이다
    assert await _send_logs(dispatch.id) == [("AVAILABLE", first_admin.id)]
    log = await AuditLog.get(action=AuditAction.CHECKUP_RESULT_UPDATED)
    assert log.target_id == str(checkup_result_id)


async def test_upload_bulk_lookup_missed_retries_and_overwrites(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    admin = await create_account(account_role=AccountRole.ADMIN)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    headers = await _headers(client, admin)
    checkup_result_id = await _single_create(client, headers, center)
    miss_duplicate_lookup_once(mocker)

    data = await _upload(client, headers, _xlsx(_row("H00007", 70)))

    # 처음에는 새로 저장하다 고유 제약에 걸리고, 다시 처리할 때 먼저 있던 결과를 덮어쓴다
    assert data["rows"][0]["status"] == "UPDATED"
    assert await CheckupResult.all().count() == 1
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert [detail.value for detail in details] == ["70"]


@pytest.mark.parametrize("hospital", ["위염 의심", " 위염 의심 ", None])
async def test_upload_bulk_overwrite_same_or_blank_hospital_summary_keeps_it(
    client: AsyncClient, hospital: str | None
) -> None:
    # 덮어쓸 때 같은 글이거나 빈 칸이면 병원 소견을 그대로 둔다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    checkup_result_id = await _single_create(client, headers, center, hospital="위염 의심")

    data = await _upload(client, headers, _xlsx(_row("H00007", 70, hospital=hospital)))

    assert data["rows"][0]["status"] == "UPDATED"
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    summaries = await CheckupResultSummary.filter(dispatch_id=dispatch.id)
    assert [item.summary for item in summaries] == ["위염 의심"]


async def test_upload_bulk_ch673_is_saved_as_result_value(client: AsyncClient) -> None:
    # CH673 은 다른 검사와 같은 결과 값이다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    await create_small_checkup(code="CH673", name="종합소견")

    data = await _upload(
        client, headers, _xlsx(_row("H00007", 55, "이상 소견 없음"), codes=("CH131", "CH673"))
    )

    assert data["successCount"] == 1
    result = await CheckupResult.get(center_id=center.id)
    details = await CheckupResultDetail.filter(checkup_result_id=result.id).order_by("id")
    assert [detail.value for detail in details] == ["55", "이상 소견 없음"]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=result.id)
    assert not await CheckupResultSummary.filter(dispatch_id=dispatch.id).exists()


@pytest.mark.parametrize("send_state", list(SendState))
async def test_upload_bulk_any_send_state_overwrites_and_keeps_send(
    client: AsyncClient, send_state: SendState
) -> None:
    # 발송한 뒤에도 덮어쓴다. 발송 상태와 발송일은 그대로다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    checkup_result_id = await _single_create(client, headers, center)
    send_date = date(2026, 12, 3)
    await CheckupResultDispatch.filter(checkup_result_id=checkup_result_id).update(
        send_state=send_state, send_date=send_date
    )

    data = await _upload(client, headers, _xlsx(_row("H00007", 70)))

    assert data["rows"] == [
        {"row": 4, "status": "UPDATED", "reason": None, "smallCheckupCodes": None}
    ]
    details = await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
    assert [detail.value for detail in details] == ["70"]
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    assert (dispatch.send_state, dispatch.send_date) == (send_state, send_date)
    assert [state for state, _ in await _send_logs(dispatch.id)] == ["AVAILABLE"]


@pytest.mark.parametrize(("value", "expected"), [(70, (True, True)), (35, (False, False))])
async def test_upload_bulk_overwrite_changed_value_turns_on_marks(
    client: AsyncClient, value: int, expected: tuple[bool, bool]
) -> None:
    # 발송성공 뒤 다시 예약한 건. 값이 바뀐 덮어쓰기만 예약 후 결과 변경과 정정 발송 필요를 켠다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    checkup_result_id = await _single_create(client, headers, center)
    dispatch = await CheckupResultDispatch.get(checkup_result_id=checkup_result_id)
    await CheckupResultDispatch.filter(id=dispatch.id).update(send_state=SendState.WAIT)
    await CheckupResultDispatchStateLog.create(
        dispatch_id=dispatch.id, state_type=DispatchStateType.SEND, state=SendState.SUCCESS
    )

    data = await _upload(client, headers, _xlsx(_row("H00007", value)))

    assert data["rows"][0]["status"] == "UPDATED"
    await dispatch.refresh_from_db()
    assert (
        dispatch.is_changed_after_reservation,
        dispatch.is_correction_send_required,
    ) == expected


@pytest.mark.parametrize(("value", "expected"), [(70, True), (35, False)])
async def test_upload_bulk_overwrite_marks_changed_after_confirm(
    client: AsyncClient, value: int, expected: bool
) -> None:
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    checkup_result_id = await _single_create(client, headers, center)
    dispatches = CheckupResultDispatch.filter(checkup_result_id=checkup_result_id)
    await dispatches.update(evaluation_state=EvaluationState.AI_CONFIRM)

    data = await _upload(client, headers, _xlsx(_row("H00007", value)))

    assert data["rows"][0]["status"] == "UPDATED"
    dispatch = await dispatches.get()
    assert dispatch.is_changed_after_confirm is expected


async def test_upload_bulk_overwrite_confirmed_while_sending_marks_changed_after_confirm(
    client: AsyncClient, mocker: MockerFixture
) -> None:
    # 같은 결과가 두 줄이면 뒤 줄에서 바뀐 것도 본다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()
    checkup_result_id = await _single_create(client, headers, center)
    dispatches = CheckupResultDispatch.filter(checkup_result_id=checkup_result_id)
    await dispatches.update(evaluation_state=EvaluationState.AI_SUCCESS)

    async def confirm(*_: Any) -> None:
        await dispatches.update(evaluation_state=EvaluationState.AI_CONFIRM)

    mocker.patch.object(InnerpinkClient, "re_enqueue", side_effect=confirm)

    await _upload(client, headers, _xlsx(_row("H00007", 35), _row("H00007", 70)))

    dispatch = await dispatches.get()
    assert dispatch.is_changed_after_confirm is True


async def test_upload_bulk_same_person_twice_in_file_later_row_overwrites(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_hdl()

    data = await _upload(client, headers, _xlsx(_row("H00007", 55), _row("H00007", 60)))

    assert [row["status"] for row in data["rows"]] == ["CREATED", "UPDATED"]
    details = await CheckupResultDetail.all()
    assert [detail.value for detail in details] == ["60"]
    # 한 결과는 한 번만 보낸다. 처음 줄이 새 등록이라 큐 등록이고, 마지막 값이 실린다
    assert innerpink.paths() == ["/queue/enqueue"]
    assert innerpink.body()["checkup_details"][0]["value"] == "60"
    dispatch = await CheckupResultDispatch.get()
    assert dispatch.evaluation_transaction_id == innerpink.body()["transaction_id"]


async def test_upload_bulk_ai_server_failure_keeps_rows_and_sets_fail(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_hdl()
    innerpink.status_codes["/queue/enqueue"] = 500

    data = await _upload(
        client, headers, _xlsx(_row("H00007", 55), _row("H00007", 60, name="김철수"))
    )

    # 한 건이 실패해도 다음 건을 보낸다. 등록은 그대로 성공이다
    assert data["successCount"] == 2
    assert innerpink.paths() == ["/queue/enqueue", "/queue/enqueue"]
    states = [dispatch.evaluation_state for dispatch in await CheckupResultDispatch.all()]
    assert states == [EvaluationState.AI_FAILURE, EvaluationState.AI_FAILURE]


async def test_upload_bulk_hospital_user_fails_only_rows_out_of_scope(
    client: AsyncClient,
) -> None:
    group = await create_center_group()
    own = await create_checkup_center(code="H00007", group=group)
    await create_checkup_center(code="H00008", group=group)
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)
    assert own.access_scope == CenterAccessScope.CENTER
    await _given_hdl()

    data = await _upload(
        client,
        await _headers(client, account),
        _xlsx(_row("H00008", 55), _row("H00007", 55), _row("H99998", 55)),
    )

    assert [(row["status"], row["reason"]) for row in data["rows"]] == [
        ("FAILED", "CENTER_ACCESS_DENIED"),
        ("CREATED", None),
        ("FAILED", "CENTER_CODE_NOT_FOUND"),
    ]


async def test_upload_bulk_unknown_code_returns_400_and_saves_nothing(
    client: AsyncClient,
) -> None:
    # 3행 코드가 DB 에 없으면 값이 비어 있어도 잘못된 양식이다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()

    response = await client.post(
        _UPLOAD_URL,
        headers=headers,
        files={
            "file": (
                "결과.xlsx",
                _xlsx(_row("H00007", 55), codes=("CH131", "CH503", "CH 520")),
                _XLSX,
            )
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BULK_UPLOAD_TEMPLATE_INVALID"
    assert response.json()["error"]["details"] == [{"smallCheckupCodes": ["CH 520", "CH503"]}]
    assert not await CheckupResult.filter(center_id=center.id).exists()


async def test_upload_bulk_old_template_with_result_column_returns_400(
    client: AsyncClient,
) -> None:
    # A열이 처리결과인 양식은 기본 칸 제목이 제자리에 없어 잘못된 양식이다
    headers = await _admin_headers(client)
    center = await create_checkup_center(code="H00007")
    await _given_hdl()

    response = await client.post(
        _UPLOAD_URL,
        headers=headers,
        files={
            "file": (
                "결과.xlsx",
                _xlsx([None, *_row("H00007", 55)], headers=["처리결과", *_HEADERS[:8]]),
                _XLSX,
            )
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BULK_UPLOAD_TEMPLATE_INVALID"
    assert response.json()["error"]["details"] == [
        {"columns": ["A", "B", "C", "D", "E", "F", "G", "H", "I"]}
    ]
    assert not await CheckupResult.filter(center_id=center.id).exists()


async def test_upload_bulk_inactive_code_with_value_fails_row(client: AsyncClient) -> None:
    # 사용 중지 항목은 양식에 없지만 열을 직접 넣어도 막는다.
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await _given_hdl()
    await create_small_checkup(code="CH232", is_active=False)

    data = await _upload(
        client,
        headers,
        _xlsx(
            _row("H00007", 55, "1"),
            _row("H00007", 55, None, name="김철수"),
            codes=("CH131", "CH232"),
        ),
    )

    assert data["rows"] == [
        {
            "row": 4,
            "status": "FAILED",
            "reason": "CHECKUP_RESULT_NOT_ALLOWED",
            "smallCheckupCodes": ["CH232"],
        },
        {"row": 5, "status": "CREATED", "reason": None, "smallCheckupCodes": None},
    ]


async def test_upload_bulk_not_xlsx_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.post(
        _UPLOAD_URL, headers=headers, files={"file": ("결과.xls", b"old excel", _XLSX)}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BULK_UPLOAD_FILE_TYPE_INVALID"


async def test_upload_bulk_without_file_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    response = await client.post(_UPLOAD_URL, headers=headers)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_upload_bulk_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(_UPLOAD_URL, files={"file": ("결과.xlsx", _xlsx(), _XLSX)})

    assert response.status_code == 401


async def test_upload_bulk_fills_health_ages_and_refills_only_changed_result(
    client: AsyncClient, health_age_server: FakeHealthAge
) -> None:
    headers = await _admin_headers(client)
    await create_checkup_center(code="H00007")
    await create_small_checkup_criteria(
        small_checkup=await create_small_checkup(
            code="CH131", unit="mg/dL", value_type=SmallCheckupValueType.DECIMAL
        )
    )
    health_age_server.organs = {"hepato": health_age(50.0)}
    await _upload(client, headers, _xlsx(_row("H00007", "35"), _row("H00007", "36", name="김철수")))
    first_ages = [row.health_age for row in await CheckupResultHealthAge.all()]

    # 홍길동만 값이 바뀐다
    health_age_server.organs = {"hepato": health_age(60.0)}
    await _upload(client, headers, _xlsx(_row("H00007", "99"), _row("H00007", "36", name="김철수")))

    assert first_ages == [50.0, 50.0]
    saved = await CheckupResultHealthAge.all().values_list(
        "checkup_result__target_name", "health_age"
    )
    assert sorted(saved) == [("김철수", 50.0), ("홍길동", 60.0)]
