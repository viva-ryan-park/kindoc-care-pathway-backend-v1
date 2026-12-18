from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Response, UploadFile

from app.auth.dependencies import get_client_info, get_current_account
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_result_uploads.dependencies import get_checkup_result_upload_service
from app.checkup_result_uploads.schemas import CheckupResultBulkUploadResponse
from app.checkup_result_uploads.service import MAX_FILE_BYTES, CheckupResultUploadService
from app.core.responses import ApiResponse, ok

_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# 기존 양식 파일 이름과 같다. 한글이라 filename* 로 보내고,
# 그것을 못 읽는 클라이언트를 위해 영문 이름을 함께 둔다.
_TEMPLATE_FILE_NAME = "검진결과_대상자_일괄등록.xlsx"
_TEMPLATE_DISPOSITION = (
    'attachment; filename="checkup_result_bulk_template.xlsx"; '
    f"filename*=UTF-8''{quote(_TEMPLATE_FILE_NAME)}"
)

# 검진 결과 일괄 등록 (엑셀). 검진 결과 도메인이 커져 하위 도메인으로 나눴다 (conventions §1.2).
router = APIRouter(prefix="/checkup-results", tags=["검진 결과"])


@router.get(
    "/bulk-template",
    response_class=Response,
    responses={200: {"content": {_XLSX_MEDIA_TYPE: {}}, "description": "일괄 등록 양식"}},
    summary="검진 결과 일괄 등록 양식 내려받기",
)
async def download_bulk_template(
    _current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[CheckupResultUploadService, Depends(get_checkup_result_upload_service)],
) -> Response:
    """지금의 결과 입력 항목으로 만든 일괄 등록 양식(xlsx)을 내려준다.

    시트 이름·1행 이름·2행 단위·3행 칸 제목과 코드·4행부터 데이터는 기존 양식과 같다.
    A~I열은 병원코드부터 병원 소견까지 기본 칸이고(기존 A열 처리결과는 뺌), 결과 값은 J열부터
    결과 입력 대상이면서 사용 중인 소분류를 CH 번호 순으로 둔다.
    """
    content = await service.build_bulk_template()
    return Response(
        content=content,
        media_type=_XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": _TEMPLATE_DISPOSITION},
    )


@router.post(
    "/bulk",
    response_model=ApiResponse[CheckupResultBulkUploadResponse],
    summary="검진 결과 일괄 등록",
)
async def upload_bulk(
    file: Annotated[UploadFile, File(description="일괄 등록 양식 (xlsx)")],
    background_tasks: BackgroundTasks,
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupResultUploadService, Depends(get_checkup_result_upload_service)],
) -> ApiResponse[CheckupResultBulkUploadResponse]:
    """일괄 등록 양식의 4행부터 한 줄씩 등록하고 줄별 결과를 돌려준다.

    줄마다 개별 등록과 같은 검사를 하고, 수검자·센터·검진일이 같은 결과가 있으면 덮어쓴다.
    소견확정이거나 발송 상태가 있는 결과는 덮지 않고 그 줄을 CHECKUP_RESULT_LOCKED 로 실패 처리한다.
    결과 메일은 보내지 않는다 (기존과 다름).
    저장한 결과는 응답한 뒤 백그라운드에서 한 건씩 AI 서버에 보낸다. 응답의 종합소견 상태는 없다.

    - 400 BULK_UPLOAD_FILE_TYPE_INVALID: xlsx 가 아니거나 열 수 없음
    - 400 BULK_UPLOAD_TEMPLATE_INVALID: 양식 시트가 없거나, 3행 기본 칸 제목이 제자리에 없거나
      (details 에 columns), 3행 검사 코드가 DB 에 없음 (details 에 smallCheckupCodes).
      이때는 아무 줄도 저장하지 않는다.
    - 400 BULK_UPLOAD_FILE_TOO_LARGE: 5 MB 넘음
    - 400 BULK_UPLOAD_TOO_MANY_ROWS: 데이터 1,000줄 넘음
    """
    # 상한보다 1바이트 더 읽어 넘었는지만 본다
    content = await file.read(MAX_FILE_BYTES + 1)
    result = await service.upload_bulk(file.filename, content, current_account, client)
    # 저장한 결과는 응답한 뒤 한 건씩 AI 서버에 보낸다 (기존과 같음)
    background_tasks.add_task(service.request_ai_summaries, result.saved_results)
    return ok(result.response)
