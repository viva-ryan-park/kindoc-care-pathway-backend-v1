"""유소견 판정 항목 119개에 판정용 이름과 판정 중분류를 넣고, 빈 판정 분류와 단위를 채운다.

값은 AI 서버의 판정 기준(finding_criteria.py)에서 옮겼다.
"""

from tortoise import migrations
from tortoise.migrations import operations as ops

# 판정 중분류 → 소분류 코드 → 판정용 이름
EVALUATION_NAMES = {
    "내시경": {
        "CH230": "대장내시경",
        "CH231": "수면대장내시경",
        "CH238": "위내시경",
        "CH239": "수면위내시경",
        "CH241": "경비내시경",
        "CH242": "위+대장 수면내시경",
    },
    "초음파": {
        "CH265": "갑상선초음파",
        "CH266": "전립선초음파",
        "CH267": "복부초음파",
        "CH268": "상복부초음파",
        "CH269": "하복부초음파",
        "CH270": "질초음파",
        "CH271": "심장초음파",
        "CH272": "경동맥초음파",
        "CH273": "대동맥초음파",
        "CH274": "유방초음파",
        "CH504": "간초음파",
        "CH588": "자궁, 난소초음파",
        "CH589": "골반초음파",
        "CH590": "하지혈관초음파",
        "CH669": "간경화초음파",
        "CH704": "근골격초음파",
    },
    "CT": {
        "CH275": "무릎CT",
        "CH276": "복부지방CT",
        "CH277": "부비동CT",
        "CH278": "뇌혈관+경동맥CT",
        "CH279": "복부+골반CT",
        "CH280": "폐+심장CT",
        "CH281": "뇌혈관CT",
        "CH282": "머리MD CT",
        "CH283": "뇌 CT",
        "CH284": "복부 CT",
        "CH285": "췌장CT",
        "CH286": "신장CT",
        "CH287": "간CT",
        "CH288": "골반",
        "CH289": "심장",
        "CH290": "경추",
        "CH291": "요추",
        "CH292": "척추",
        "CH293": "흉추",
        "CH294": "관상동맥",
        "CH295": "경동맥",
        "CH296": "심장MD",
        "CH297": "폐",
        "CH298": "폐 정밀",
        "CH299": "흉부",
        "CH331": "뇌 PET",
        "CH332": "몸통 PET",
        "CH333": "전신 PET",
        "CH527": "심혈관 3D",
        "CH528": "심장비만",
        "CH529": "통풍",
        "CH530": "골다공증",
        "CH531": "골반꼬리뼈",
        "CH532": "측두골",
        "CH533": "안면윤곽",
        "CH534": "아밀로이드 PET",
        "CH587": "심장칼슘스코어링 CT",
        "CH675": "어깨CT",
    },
    "MRI/MRA": {
        "CH300": "간MRE",
        "CH301": "골반MRI",
        "CH302": "어깨MRI",
        "CH303": "손목MRI",
        "CH304": "관절 MRI",
        "CH305": "무릎 MRI",
        "CH306": "발목 MRI",
        "CH307": "전립선 MRI",
        "CH308": "뇌 MRI+MRA",
        "CH309": "뇌 MRI+diffusion",
        "CH313": "뇌 MRA",
        "CH314": "뇌혈관 MRA",
        "CH316": "뇌 MRI",
        "CH317": "뇌 screen MRI",
        "CH318": "뇌 Limited MRI",
        "CH319": "간 MRI",
        "CH320": "췌장 MRI",
        "CH321": "복부 MRI",
        "CH322": "전신 MRI",
        "CH323": "목 MRA",
        "CH324": "허리 MRA",
        "CH325": "경추 MRI",
        "CH326": "요추 MRI",
        "CH327": "흉추 MRI",
        "CH328": "척추 MRI",
        "CH329": "경동맥 MRA",
        "CH330": "유방 MRI",
        "CH535": "해마 MRI",
        "CH536": "뇌MRI + 뇌MRA + 3D 목MRA",
        "CH537": "지방간 MRI",
    },
    "골밀도검사": {
        "CH150": "요추 골밀도",
        "CH151": "요추 골밀도 Tscore",
        "CH152": "요추 골밀도 Z-score",
        "CH153": "대퇴부 골밀도",
        "CH154": "대퇴부 골밀도 Tscore",
        "CH155": "대퇴부 골밀도 Zscore",
        "CH157": "기타 골밀도 Tscore",
        "CH156": "기타 골밀도 Zscore",
        "CH158": "기타 골밀도",
        "CH159": "정밀 골밀도",
    },
    "흉부방사선촬영": {
        "CH262": "흉부 X-RAY(정면)",
        "CH263": "흉부 X-RAY(측면)",
    },
    "폐기능": {
        "CH61": "폐기능",
    },
    "유방Mammo": {
        "CH255": "유방조영술",
        "CH264": "유방 X-RAY",
    },
    "심전도": {
        "CH123": "심전도",
    },
    "혈압": {
        "CH34": "혈압 이완기",
        "CH33": "혈압 수축기",
    },
    "공복혈당": {
        "CH164": "공복혈당",
    },
    "당화혈색소(Hba1c)": {
        "CH161": "당화혈색소(Hba1c)",
    },
    "총콜레스테롤": {
        "CH129": "T.Cholesterol",
    },
    "HDL 콜레스테롤": {
        "CH131": "HDL",
    },
    "중성지방": {
        "CH130": "Triglyceride",
    },
    "LDL 콜레스테롤": {
        "CH132": "LDL",
    },
    "BMI": {
        "CH385": "BMI",
    },
    "허리둘레": {
        "CH17": "허리둘레",
    },
    "비만도": {
        "CH18": "비만도",
    },
    "체지방률": {
        "CH387": "체지방률",
    },
    "체성분": {
        "CH712": "체성분",
    },
}

# 판정 분류가 비어 있던 항목
EVALUATION_GROUPS = {
    "MRI/MRA": ["CH313", "CH314", "CH316", "CH317", "CH318"],
    "골밀도 검사": ["CH150"],
    "폐결핵 및 기타 흉부질환": ["CH61"],
    "유방 Mammo": ["CH264"],
    "당뇨병": ["CH161"],
    "비만": ["CH18", "CH387", "CH712"],
}

# 단위가 비어 있던 항목
UNITS = {"CH385": "kg/m2", "CH18": "%"}


async def fill(apps, schema_editor):
    small_checkup_model = apps.get_model("models", "SmallCheckup")

    # 검사항목을 아직 넣지 않은 DB 는 넣을 대상이 없다
    if not await small_checkup_model.exists():
        return

    codes = [code for names in EVALUATION_NAMES.values() for code in names]
    existing_codes = set(
        await small_checkup_model.filter(code__in=codes).values_list("code", flat=True)
    )
    missing = [code for code in codes if code not in existing_codes]
    if missing:
        raise RuntimeError(f"판정 항목이 검사항목에 없다: {', '.join(missing)}")

    for sub_group, names in EVALUATION_NAMES.items():
        for code, name in names.items():
            await small_checkup_model.filter(code=code).update(
                evaluation_name=name, evaluation_sub_group=sub_group
            )
    for group, group_codes in EVALUATION_GROUPS.items():
        await small_checkup_model.filter(code__in=group_codes).update(evaluation_group=group)
    for code, unit in UNITS.items():
        await small_checkup_model.filter(code=code).update(unit=unit)


async def clear(apps, schema_editor):
    small_checkup_model = apps.get_model("models", "SmallCheckup")
    group_codes = [code for codes in EVALUATION_GROUPS.values() for code in codes]
    await small_checkup_model.all().update(evaluation_name=None, evaluation_sub_group=None)
    await small_checkup_model.filter(code__in=group_codes).update(evaluation_group=None)
    await small_checkup_model.filter(code__in=list(UNITS)).update(unit="")


class Migration(migrations.Migration):
    dependencies = [("models", "0017_add_evaluation_names")]

    initial = False

    operations = [ops.RunPython(fill, clear)]
