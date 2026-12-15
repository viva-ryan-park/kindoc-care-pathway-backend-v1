from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.enums.checkup_centers import CenterAccessScope


class HospitalCategory(Model, BaseMixin):
    """병원규모 (기존 hospital_categories 와 같은 칸).

    추가·수정 기능이 없다. 담당자가 DB 에 직접 넣는다 (docs/guide/center-data-import.md).
    """

    # 기존 칸 이름(node_code)을 그대로 쓴다.
    legacy_code = fields.IntField(source_field="node_code", description="기존 분류 코드")
    name = fields.CharField(
        max_length=10, description="병원규모 이름. 센터 등록·수정은 이 이름으로 찾는다"
    )
    description = fields.CharField(max_length=50, default="", description="설명")
    code = fields.CharField(max_length=10, description="병원규모 코드")
    # 0 이면 선택지에 보이지 않는다.
    sort = fields.IntField(default=0, description="선택지 순서. 0 이면 선택지에서 뺀다")

    class Meta:
        table = "hospital_categories"


class CenterGroup(Model, BaseMixin):
    """병원대분류 (기존 center_groups 와 같은 칸).

    센터를 등록·수정할 때 이름으로 찾고 없으면 만든다. 따로 추가·수정·삭제하지 않는다.
    같은 병원대분류의 센터는 병원 담당자가 볼 수 있는 범위가 같다.
    """

    # 기존과 달리 고유 제약을 둔다. 이름으로 찾으므로 같은 이름이 둘이면 어느 것인지 정할 수 없다.
    group_name = fields.CharField(max_length=100, unique=True, description="병원대분류 이름")

    class Meta:
        table = "center_groups"


class CheckupCenter(Model, BaseMixin):
    """검진센터 (기존 checkup_centers 가운데 병원 등록 '기본정보'에 해당하는 칸).

    칸 이름과 형식은 기존과 같다. 회원 앱에서만 쓰던 칸(소개, 진료시간, 좌표 등)은 두지 않는다.
    """

    code = fields.CharField(max_length=50, unique=True, description="병원코드 (H 뒤에 숫자)")
    name_kor = fields.CharField(max_length=100, description="병원명")
    # 같은 병원대분류의 센터끼리 데이터를 함께 볼지는 access_scope 가 정한다.
    group: fields.ForeignKeyNullableRelation[CenterGroup] = fields.ForeignKeyField(
        "models.CenterGroup",
        related_name="checkup_centers",
        null=True,
        on_delete=fields.RESTRICT,
        description="병원대분류. 없으면 비어 있다",
    )
    group_id: int | None
    hospital_category: fields.ForeignKeyRelation[HospitalCategory] = fields.ForeignKeyField(
        "models.HospitalCategory",
        related_name="checkup_centers",
        on_delete=fields.RESTRICT,
        description="병원규모",
    )
    hospital_category_id: int
    tel = fields.CharField(max_length=20, description="연락처")
    address_full = fields.CharField(max_length=300, description="주소 (도로명과 상세 주소)")
    # 꺼지면 병원 담당자의 데이터 범위에서 빠지고, 이 센터로 데이터를 넣을 수 없다.
    # 로그인은 막지 않는다.
    is_operation = fields.BooleanField(default=True, description="운영 여부")
    # 기존에 없는 칸. 기본값은 가장 좁은 범위다.
    access_scope = fields.CharEnumField(
        CenterAccessScope,
        max_length=20,
        default=CenterAccessScope.CENTER,
        description=(
            "병원 담당자 데이터 접근 범위. "
            "CENTER 면 소속 센터만, CENTER_GROUP 이면 같은 병원대분류 센터"
        ),
    )

    class Meta:
        table = "checkup_centers"
