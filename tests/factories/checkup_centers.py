"""센터 테스트 데이터."""

from itertools import count

from app.db.models import CenterGroup, CheckupCenter, HospitalCategory
from app.enums.checkup_centers import CenterAccessScope

_sequence = count(1)


async def create_hospital_category(
    *, name: str = "종합병원", code: str | None = None, sort: int = 1
) -> HospitalCategory:
    """DB 에 저장한다 (통합 테스트용). 코드를 주지 않으면 겹치지 않는 코드를 붙인다."""
    number = next(_sequence)
    return await HospitalCategory.create(
        legacy_code=number, name=name, code=code or f"C{number}", sort=sort
    )


async def create_center_group(*, group_name: str = "KMI") -> CenterGroup:
    """DB 에 저장한다 (통합 테스트용)."""
    return await CenterGroup.create(group_name=group_name)


def build_checkup_center(
    *, id: int = 7, code: str = "H00007", name_kor: str = "KMI 강남"
) -> CheckupCenter:
    """DB 에 저장하지 않은 모델 객체 (단위 테스트용)."""
    return CheckupCenter(
        id=id,
        code=code,
        name_kor=name_kor,
        hospital_category_id=1,
        tel="0212345678",
        address_full="서울 강남구 테헤란로 123, 5층",
        is_operation=True,
    )


async def create_checkup_center(
    *,
    code: str | None = None,
    name_kor: str = "강남센터",
    group: CenterGroup | None = None,
    hospital_category: HospitalCategory | None = None,
    tel: str = "0212345678",
    is_operation: bool = True,
    access_scope: CenterAccessScope = CenterAccessScope.CENTER,
) -> CheckupCenter:
    """DB 에 저장한다 (통합 테스트용). 코드를 주지 않으면 겹치지 않는 코드를 붙인다.

    병원규모를 주지 않으면 새로 만든다.
    """
    return await CheckupCenter.create(
        code=code or f"H{next(_sequence):05d}",
        name_kor=name_kor,
        group=group,
        hospital_category=hospital_category or await create_hospital_category(),
        tel=tel,
        address_full="서울 강남구 테헤란로 123, 5층",
        is_operation=is_operation,
        access_scope=access_scope,
    )
