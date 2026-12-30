"""유소견 판정 항목 119개에 판정용 이름, 화면 묶음, 판정 범위를 넣는다.

판정용 이름과 판정 범위는 AI 서버의 판정 기준(finding_criteria.py)에서 옮겼다.
범위는 최소 이상 ~ 최대 미만이고 None 은 끝이 없다. 한 등급의 끝이 다음 등급의 시작이다.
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

# (등급, 최소, 최대). LOW 정상, MEDIUM 경계, HIGH 질환의심
BONE_DENSITY_RANGES = [("LOW", -1, None), ("MEDIUM", -2.5, -1), ("HIGH", None, -2.5)]

# 남녀 범위가 같은 항목
COMMON_RANGES = {
    "CH151": BONE_DENSITY_RANGES,  # 요추 골밀도 T-score
    "CH152": BONE_DENSITY_RANGES,  # 요추 골밀도 Z-score
    "CH154": BONE_DENSITY_RANGES,  # 대퇴부 골밀도 T-score
    "CH155": BONE_DENSITY_RANGES,  # 대퇴부 골밀도 Z-score
    "CH156": BONE_DENSITY_RANGES,  # 기타 골밀도 Z-score
    "CH157": BONE_DENSITY_RANGES,  # 기타 골밀도 T-score
    # 혈압(수축기)
    "CH33": [("LOW", 0, 120), ("MEDIUM", 120, 140), ("HIGH", 140, None)],
    # 혈압(이완기)
    "CH34": [("LOW", 0, 80), ("MEDIUM", 80, 90), ("HIGH", 90, None)],
    # 공복혈당
    "CH164": [("LOW", 0, 100), ("MEDIUM", 100, 126), ("HIGH", 126, None)],
    # 당화혈색소
    "CH161": [("LOW", 0, 5.7), ("MEDIUM", 5.7, 6.5), ("HIGH", 6.5, None)],
    # 총콜레스테롤
    "CH129": [("LOW", 0, 200), ("MEDIUM", 200, 240), ("HIGH", 240, None)],
    # HDL
    "CH131": [("LOW", 60, None), ("MEDIUM", 40, 60), ("HIGH", 0, 40)],
    # 중성지방
    "CH130": [("LOW", 0, 150), ("MEDIUM", 150, 200), ("HIGH", 200, None)],
    # LDL
    "CH132": [("LOW", 0, 130), ("MEDIUM", 130, 160), ("HIGH", 160, None)],
    # BMI. 질환의심이 낮은 쪽과 높은 쪽 둘이다
    "CH385": [("LOW", 18.5, 25), ("MEDIUM", 25, 30), ("HIGH", 30, None), ("HIGH", None, 18.5)],
    # 허리둘레. 경계가 없다
    "CH17": [("LOW", 0, 85), ("HIGH", 85, None)],
    # 비만도. 경계가 낮은 쪽과 높은 쪽 둘이다
    "CH18": [("LOW", 90, 110), ("MEDIUM", 110, 120), ("HIGH", 120, None), ("MEDIUM", 0, 90)],
}

# 남녀 범위가 다른 항목. (등급, 남 최소, 남 최대, 여 최소, 여 최대)
GENDER_RANGES = {
    # 체지방률
    "CH387": [("LOW", 0, 20, 0, 28), ("MEDIUM", 20, 25, 28, 30), ("HIGH", 25, None, 30, None)],
}

# 글자로 판정하는 말. 맞는 말이 없으면 AI 가 판정한다
CHEST_X_RAY_KEYWORDS = {"LOW": ["정상"], "MEDIUM": ["비활동성 폐결핵"]}
KEYWORDS = {
    "CH18": {
        "LOW": ["정상체중", "표준", "정상"],
        "MEDIUM": ["과체중", "저체중"],
        "HIGH": ["고도비만", "비만"],
    },
    "CH262": CHEST_X_RAY_KEYWORDS,
    "CH263": CHEST_X_RAY_KEYWORDS,
}


def build_rows(code):
    """항목 하나의 판정 범위. 키워드는 그 등급의 첫 행에만 넣는다."""
    ranges = GENDER_RANGES.get(code) or [
        (level, minimum, maximum, minimum, maximum)
        for level, minimum, maximum in COMMON_RANGES.get(code, [])
    ]
    keywords = dict(KEYWORDS.get(code, {}))
    if not ranges:
        ranges = [(level, None, None, None, None) for level in keywords]
    return [
        {
            "evaluation_level": level,
            "evaluation_male_min": male_min,
            "evaluation_male_max": male_max,
            "evaluation_female_min": female_min,
            "evaluation_female_max": female_max,
            "evaluation_keywords": keywords.pop(level, []),
        }
        for level, male_min, male_max, female_min, female_max in ranges
    ]


async def fill(apps, schema_editor):
    small_checkup_model = apps.get_model("models", "SmallCheckup")
    criteria_model = apps.get_model("models", "SmallCheckupCriteria")
    range_model = apps.get_model("models", "SmallCheckupEvaluationRange")

    codes = [code for names in EVALUATION_NAMES.values() for code in names]
    items = {item.code: item for item in await small_checkup_model.filter(code__in=codes)}
    if missing := [code for code in codes if code not in items]:
        raise RuntimeError(f"판정 항목이 검사항목에 없다: {', '.join(missing)}")

    # 묶음을 알 수 없는 판정 항목은 유소견 화면에서 카테고리로 찾을 수 없다
    group_names = [name for name, _ in GROUPS]
    if unknown := [code for code in codes if items[code].evaluation_group not in group_names]:
        raise RuntimeError(f"유소견 묶음을 알 수 없는 판정 항목: {', '.join(unknown)}")

    for sub_group, names in EVALUATION_NAMES.items():
        for code, name in names.items():
            await small_checkup_model.filter(code=code).update(
                is_evaluation_use=True, evaluation_name=name, evaluation_sub_group=sub_group
            )
    for sort_order, (name, display_name) in enumerate(GROUPS, start=1):
        await small_checkup_model.filter(is_evaluation_use=True, evaluation_group=name).update(
            evaluation_group_display_name=display_name, evaluation_group_sort_order=sort_order
        )

    for code in codes:
        rows = build_rows(code)
        if not rows:
            continue
        criteria_ids = await criteria_model.filter(
            small_checkup_id=items[code].id, is_active=True
        ).values_list("id", flat=True)
        if len(criteria_ids) != 1:
            raise RuntimeError(f"{code} 의 지금 쓰는 해석 기준이 {len(criteria_ids)}개다")
        await range_model.bulk_create(
            [range_model(small_checkup_criteria_id=criteria_ids[0], **row) for row in rows]
        )


async def clear(apps, schema_editor):
    await apps.get_model("models", "SmallCheckupEvaluationRange").all().delete()
    await (
        apps.get_model("models", "SmallCheckup")
        .all()
        .update(
            is_evaluation_use=False,
            evaluation_name=None,
            evaluation_sub_group=None,
            evaluation_group_display_name=None,
            evaluation_group_sort_order=None,
        )
    )


class Migration(migrations.Migration):
    dependencies = [("models", "0002_fill_base_data")]

    initial = False

    operations = [ops.RunPython(fill, clear)]
