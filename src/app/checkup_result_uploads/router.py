from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response

from app.auth.dependencies import get_current_account
from app.auth.schemas import CurrentAccount
from app.checkup_result_uploads.dependencies import get_checkup_result_upload_service
from app.checkup_result_uploads.service import CheckupResultUploadService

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
    결과 값은 J열의 CH673(종합소견) 다음에, 결과 입력 대상이면서 사용 중인 소분류를
    CH 번호 순으로 둔다.
    """
    content = await service.build_bulk_template()
    return Response(
        content=content,
        media_type=_XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": _TEMPLATE_DISPOSITION},
    )
