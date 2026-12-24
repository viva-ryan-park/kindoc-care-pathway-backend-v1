"""유소견 판정 항목 119개를 표시하고 판정 범위를 넣는다.

값은 AI 서버의 판정 기준(finding_criteria.py)에서 옮겼다.
범위는 최소 이상 ~ 최대 미만이고 None 은 끝이 없다. 한 등급의 끝이 다음 등급의 시작이다.
"""

from tortoise import migrations
from tortoise.migrations import operations as ops

# 글자로 판정하는 항목은 범위 없이 판정 항목으로만 표시한다
EVALUATION_CODES = """
    CH230 CH231 CH238 CH239 CH241 CH242 CH265 CH266 CH267 CH268 CH269 CH270 CH271 CH272
    CH273 CH274 CH504 CH588 CH589 CH590 CH669 CH704 CH275 CH276 CH277 CH278 CH279 CH280
    CH281 CH282 CH283 CH284 CH285 CH286 CH287 CH288 CH289 CH290 CH291 CH292 CH293 CH294
    CH295 CH296 CH297 CH298 CH299 CH331 CH332 CH333 CH527 CH528 CH529 CH530 CH531 CH532
    CH533 CH534 CH587 CH675 CH300 CH301 CH302 CH303 CH304 CH305 CH306 CH307 CH308 CH309
    CH313 CH314 CH316 CH317 CH318 CH319 CH320 CH321 CH322 CH323 CH324 CH325 CH326 CH327
    CH328 CH329 CH330 CH535 CH536 CH537 CH150 CH151 CH152 CH153 CH154 CH155 CH157 CH156
    CH158 CH159 CH262 CH263 CH61 CH255 CH264 CH123 CH34 CH33 CH164 CH161 CH129 CH131 CH130
    CH132 CH385 CH17 CH18 CH387 CH712
""".split()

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

# 글자로 판정하는 말. 흉부 X-RAY 는 정상·경계의 말이 없으면 질환의심이다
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

    # 검사항목을 아직 넣지 않은 DB 는 넣을 대상이 없다
    if not await small_checkup_model.exists():
        return

    ids = dict(
        await small_checkup_model.filter(code__in=EVALUATION_CODES).values_list("code", "id")
    )
    missing = [code for code in EVALUATION_CODES if code not in ids]
    if missing:
        raise RuntimeError(f"판정 항목이 검사항목에 없다: {', '.join(missing)}")

    await small_checkup_model.filter(id__in=ids.values()).update(is_evaluation_use=True)

    for code in EVALUATION_CODES:
        rows = build_rows(code)
        if not rows:
            continue
        criteria_ids = await criteria_model.filter(
            small_checkup_id=ids[code], is_active=True
        ).values_list("id", flat=True)
        if len(criteria_ids) != 1:
            raise RuntimeError(f"{code} 의 지금 쓰는 해석 기준이 {len(criteria_ids)}개다")
        for row in rows:
            await range_model.create(small_checkup_criteria_id=criteria_ids[0], **row)


async def clear(apps, schema_editor):
    await apps.get_model("models", "SmallCheckupEvaluationRange").all().delete()
    await (
        apps.get_model("models", "SmallCheckup")
        .filter(code__in=EVALUATION_CODES)
        .update(is_evaluation_use=False)
    )


class Migration(migrations.Migration):
    dependencies = [("models", "0005_small_checkup_evaluation_ranges")]

    initial = False

    operations = [ops.RunPython(fill, clear)]
