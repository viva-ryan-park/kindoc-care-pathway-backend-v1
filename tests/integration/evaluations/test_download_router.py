"""유소견 현황 CSV 내려받기 API 통합 테스트 — HTTP 요청부터 DB 까지."""

import csv
import io
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from httpx import AsyncClient

from app.db.models import (
    AccessLog,
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    SmallCheckup,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    CheckupType,
    EvaluationLevel,
    EvaluationState,
    ReservationType,
)
from app.lib.timezones import KST
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.logins import post_login

_URL = "/api/v1/evaluations/download"
_DAY = "2026-12-01"
_DAY_START = datetime(2026, 11, 30, 15, tzinfo=UTC)
_BASE_COLUMNS = [
    "예약방식",
    "검진타입",
    "병원명",
    "이름",
    "생년월일",
    "성별",
    "연락처",
    "검진완료일",
    "정보제공동의",
    "상태",
]


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await post_login(client, json={"email": account.email, "password": PASSWORD})
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    return await _headers(client, await create_account(account_role=AccountRole.ADMIN))


async def _given_result(
    center: CheckupCenter,
    *,
    name: str = "홍길동",
    state: EvaluationState = EvaluationState.AI_SUCCESS,
    edited_at: datetime = _DAY_START,
) -> CheckupResultDispatch:
    checkup_result = await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name=name,
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        center=center,
        checkup_type=CheckupType.TOTAL,
        checkup_date=_DAY_START,
    )
    return await CheckupResultDispatch.create(
        checkup_result=checkup_result,
        resv_type=ReservationType.WALK_IN,
        target_phone="01012345678",
        evaluation_state=state,
        evaluation_edited_at=edited_at,
    )


async def _given_evaluation(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    level: EvaluationLevel | None = EvaluationLevel.HIGH,
    origin: str = "160",
) -> None:
    await CheckupResultEvaluation.create(
        dispatch=dispatch,
        small_checkup=small_checkup,
        level=level,
        origin_value=origin,
        ai_ref_value="100 미만",
        ai_ref_unit="mg/dL",
    )


async def _download(
    client: AsyncClient, headers: dict[str, str], **params: Any
) -> tuple[list[str], list[dict[str, str]]]:
    query = {"startDate": _DAY, "endDate": _DAY, **params}
    response = await client.get(_URL, headers=headers, params=query)
    assert response.status_code == 200, response.text
    # 엑셀이 한글을 읽도록 BOM 이 붙는다
    assert response.content.startswith(b"\xef\xbb\xbf")
    reader = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline=""))
    return list(reader.fieldnames or []), list(reader)


async def test_download_evaluations_returns_csv_with_groups(client: AsyncClient) -> None:
    center = await create_checkup_center(name_kor="강남센터")
    hdl = await create_small_checkup(name="HDL 콜레스테롤", evaluation_group="이상지질혈증")
    ldl = await create_small_checkup(name="LDL 콜레스테롤", evaluation_group="이상지질혈증")
    sugar = await create_small_checkup(name="공복혈당", evaluation_group="당뇨")
    no_group = await create_small_checkup(name="요단백")
    await create_small_checkup(evaluation_group="당뇨")
    dispatch = await _given_result(center, state=EvaluationState.ALL_SENT)
    await _given_evaluation(dispatch, hdl, EvaluationLevel.HIGH)
    await _given_evaluation(dispatch, ldl, EvaluationLevel.MEDIUM, origin="130")
    await _given_evaluation(dispatch, no_group, EvaluationLevel.LOW, origin="음성")
    # AI 가 판정하지 못한 항목은 넣지 않는다
    await _given_evaluation(dispatch, sugar, None)

    response = await client.get(
        _URL,
        headers=await _admin_headers(client),
        params={"startDate": _DAY, "endDate": _DAY},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    today = datetime.now(KST).strftime("%Y%m%d")
    assert response.headers["content-disposition"] == (
        "attachment; filename*=UTF-8''" + quote(f"유소견현황_{today}.csv")
    )
    columns, rows = await _download(client, await _admin_headers(client))
    # 판정 그룹은 소분류 번호 순으로 처음 나온 순서, 마지막에 기타
    assert columns == [*_BASE_COLUMNS, "이상지질혈증", "당뇨", "기타"]
    assert rows == [
        {
            "예약방식": "병원",
            "검진타입": "종합",
            "병원명": "강남센터",
            "이름": "홍길동",
            "생년월일": "1980-01-02",
            "성별": "남성",
            "연락처": "01012345678",
            "검진완료일": "2026-12-01",
            "정보제공동의": "O",
            "상태": "발송완료",
            "이상지질혈증": (
                "검사: HDL 콜레스테롤\n판정: 질환의심\n검진결과: 160\n판정참고치: 100 미만"
                "\n---\n"
                "검사: LDL 콜레스테롤\n판정: 경계\n검진결과: 130\n판정참고치: 100 미만"
            ),
            "당뇨": "",
            "기타": "검사: 요단백\n판정: 정상\n검진결과: 음성\n판정참고치: 100 미만",
        }
    ]


async def test_download_evaluations_default_states_and_list_order(client: AsyncClient) -> None:
    center = await create_checkup_center()
    for name, state in [
        ("등록", EvaluationState.REGISTERED),
        ("분류중", EvaluationState.AI_PROCESSING),
        ("실패", EvaluationState.AI_FAILURE),
        ("발송완료", EvaluationState.ALL_SENT),
        ("발송중", EvaluationState.SENDING),
        ("확정", EvaluationState.AI_CONFIRM),
        ("분류", EvaluationState.AI_SUCCESS),
    ]:
        await _given_result(center, name=name, state=state)

    _, rows = await _download(client, await _admin_headers(client))

    # 상태를 고르지 않으면 분류 성공 이후 4개 상태를 목록 순서로 넣는다 (2026-12-21 결정)
    assert [(row["이름"], row["상태"]) for row in rows] == [
        ("분류", "소견분류"),
        ("확정", "소견확정"),
        ("발송중", "발송관리중"),
        ("발송완료", "발송완료"),
    ]


async def test_download_evaluations_state_filter_keeps_that_state(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await _given_result(center, name="등록", state=EvaluationState.REGISTERED)
    await _given_result(center, name="분류", state=EvaluationState.AI_SUCCESS)

    _, rows = await _download(client, await _admin_headers(client), evaluationState="REGISTERED")

    assert [(row["이름"], row["상태"]) for row in rows] == [("등록", "등록완료")]


async def test_download_evaluations_uses_list_filters_and_scope(client: AsyncClient) -> None:
    own = await create_checkup_center()
    other = await create_checkup_center()
    await _given_result(own, name="홍길동")
    await _given_result(own, name="김철수")
    await _given_result(own, name="홍길순", edited_at=datetime(2026, 11, 1, tzinfo=UTC))
    await _given_result(other, name="홍길자")
    account = await create_account(account_role=AccountRole.USER, center_id=own.id)

    _, rows = await _download(client, await _headers(client, account), search="홍")

    assert [row["이름"] for row in rows] == ["홍길동"]


async def test_download_evaluations_without_rows_returns_header_only(client: AsyncClient) -> None:
    await create_small_checkup(evaluation_group="당뇨")

    columns, rows = await _download(client, await _admin_headers(client))

    assert (columns, rows) == ([*_BASE_COLUMNS, "당뇨", "기타"], [])


async def test_download_evaluations_records_download_access_log(client: AsyncClient) -> None:
    center = await create_checkup_center()
    await _given_result(center)
    await _given_result(center)
    account = await create_account(account_role=AccountRole.ADMIN)

    await _download(client, await _headers(client, account), search="홍")

    saved = await AccessLog.get()
    assert (saved.account_id, saved.action, saved.checkup_result_id) == (
        account.id,
        AccessAction.DOWNLOAD,
        None,
    )
    assert saved.detail is not None
    assert (
        saved.detail["search"],
        saved.detail["startDate"],
        saved.detail["endDate"],
        saved.detail["rowCount"],
    ) == ("홍", _DAY, _DAY, 2)


async def test_download_evaluations_invalid_query_returns_400(client: AsyncClient) -> None:
    headers = await _admin_headers(client)

    reversed_period = await client.get(
        _URL, headers=headers, params={"startDate": "2026-12-02", "endDate": "2026-12-01"}
    )
    paging = await client.get(_URL, headers=headers, params={"page": 2})

    assert (reversed_period.status_code, paging.status_code) == (400, 400)
    assert await AccessLog.all().count() == 0


async def test_download_evaluations_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_URL)

    assert response.status_code == 401
