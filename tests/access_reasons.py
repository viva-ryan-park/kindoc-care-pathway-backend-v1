"""통합 테스트의 관리자 열람 사유 등록.

관리자는 열람 사유를 등록해야 수검자 상세를 열 수 있다.
상세는 검진 결과 상세, 유소견 상세, 유소견 보고서, 추적관찰 보고서다.
상세를 여는 테스트는 열기 전에 이 함수로 사유를 등록한다.
병원 담당자는 403 이라 아무것도 남지 않는다.
"""

from httpx import AsyncClient


async def register_access_reason(
    client: AsyncClient, headers: dict[str, str], checkup_result_id: int
) -> None:
    await client.post(
        f"/api/v1/checkup-results/{checkup_result_id}/access-reasons",
        headers=headers,
        json={"reasonCode": "CUSTOMER_INQUIRY"},
    )
