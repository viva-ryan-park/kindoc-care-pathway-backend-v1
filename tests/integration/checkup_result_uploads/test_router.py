"""검진 결과 일괄 등록 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from io import BytesIO
from urllib.parse import quote

from httpx import AsyncClient
from openpyxl import load_workbook

from app.checkup_result_uploads.service import SHEET_TITLE
from app.db.models import Account
from app.enums.accounts import AccountRole
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup

_TEMPLATE_URL = "/api/v1/checkup-results/bulk-template"


async def _headers(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login", json={"email": account.email, "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {response.json()['data']['accessToken']}"}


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
    assert [cell.value for cell in sheet[3]][9:] == ["CH673", "CH131"]
    assert [sheet["K1"].value, sheet["K2"].value] == ["HDL 콜레스테롤", "mg/dL"]


async def test_download_bulk_template_hospital_user_returns_200(client: AsyncClient) -> None:
    center = await create_checkup_center()
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)

    response = await client.get(_TEMPLATE_URL, headers=await _headers(client, account))

    assert response.status_code == 200


async def test_download_bulk_template_no_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(_TEMPLATE_URL)

    assert response.status_code == 401
