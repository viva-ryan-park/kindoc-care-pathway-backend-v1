"""유소견 판정 항목 119개에 유소견 묶음의 화면 이름과 순서를 넣는다."""

from tortoise import migrations
from tortoise.migrations import operations as ops

# (유소견 묶음 이름, 화면 이름). 적힌 순서가 화면에 보이는 순서다
GROUPS = [
    ("내시경", "내시경"),
    ("CT", "CT"),
    ("폐결핵 및 기타 흉부질환", "폐/흉부"),
    ("MRI/MRA", "MRI/MRA"),
    ("골밀도 검사", "골밀도"),
    ("초음파", "초음파"),
    ("심전도", "심전도"),
    ("유방 Mammo", "유방"),
    ("비만", "비만"),
    ("고혈압", "고혈압"),
    ("당뇨병", "당뇨"),
    ("이상지질혈증", "이상지질"),
]


async def fill(apps, schema_editor):
    evaluation_items = apps.get_model("models", "SmallCheckup").filter(is_evaluation_use=True)

    # 묶음을 알 수 없는 판정 항목은 유소견 화면에서 카테고리로 찾을 수 없다
    names = [name for name, _ in GROUPS]
    rows = await evaluation_items.values_list("code", "evaluation_group")
    unknown = sorted(code for code, group in rows if group not in names)
    if unknown:
        raise RuntimeError(f"유소견 묶음을 알 수 없는 판정 항목: {', '.join(unknown)}")

    for sort_order, (name, display_name) in enumerate(GROUPS, start=1):
        await evaluation_items.filter(evaluation_group=name).update(
            evaluation_group_display_name=display_name, evaluation_group_sort_order=sort_order
        )


async def clear(apps, schema_editor):
    await (
        apps.get_model("models", "SmallCheckup")
        .all()
        .update(evaluation_group_display_name=None, evaluation_group_sort_order=None)
    )


class Migration(migrations.Migration):
    dependencies = [("models", "0019_evaluation_group_display")]

    initial = False

    operations = [ops.RunPython(fill, clear)]
