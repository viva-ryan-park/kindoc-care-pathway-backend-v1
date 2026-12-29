"""유소견 기본 안내 문구 첫 버전과 추적 주기를 넣는다.

문구는 공통 문구 3건과 검사 전용 문구 142건(검사 71개의 경계·질환의심)이다.
주기는 판정 항목 119개의 등급마다 하나로 357건이다.
"""

from datetime import UTC, datetime

from tortoise import migrations
from tortoise.migrations import operations as ops

VERSION = 1
VERSION_DESCRIPTION = "유소견 방문 전 준비 v4.2"

# 등급별 공통 문구. LOW 정상, MEDIUM 경계, HIGH 질환의심
COMMON_TEXTS = {
    "LOW": (
        "다음 정기 검진으로 지금의 건강을 이어가요."
    ),
    "MEDIUM": (
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요."
    ),
    "HIGH": (
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요."
    ),
}

# (검사 전용 문구, 검사 코드). 경계와 질환의심이 같은 문구를 쓴다
DEDICATED_TEXTS = [
    (
        "검사 3일 전부터 씨 있는 과일·잡곡·해조류·김치·나물을 피해 주세요. 검사 전 장 정결제를 "
        "드셔야 하며, 복용 시간과 방법은 병원 안내를 따라 주세요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요. "
        "아스피린, 와파린, 클로피도그렐 등 혈액을 묽게 하는 약을 드신다면 미리 알려 주시고, 중단 "
        "여부는 담당 의사와 상의해 주세요. 마운자로, 위고비 등 GLP-1 계열 약물을 쓰신다면 예약"
        " 시 약물명과 마지막 투여일을 알려 주세요. 투여 시점에 따라 검사 일정이 조정될 수 있어요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH230
        """,
    ),
    (
        "검사 3일 전부터 씨 있는 과일·잡곡·해조류·김치·나물을 피해 주세요. 검사 전 장 정결제를 "
        "드셔야 하며, 복용 시간과 방법은 병원 안내를 따라 주세요. 산소포화도 측정을 위해 양손 "
        "엄지와 검지의 네일아트·인조손톱을 제거해 주세요. 보호자와 함께 오시고, 검사 당일 운전은 "
        "피해 주세요. 검사 당일 혈압이 높으면 안정 후 다시 측정하며, 의료진 판단에 따라 검사가 "
        "연기될 수 있어요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요. "
        "아스피린, 와파린, 클로피도그렐 등 혈액을 묽게 하는 약을 드신다면 미리 알려 주시고, 중단 "
        "여부는 담당 의사와 상의해 주세요. 마운자로, 위고비 등 GLP-1 계열 약물을 쓰신다면 예약"
        " 시 약물명과 마지막 투여일을 알려 주세요. 투여 시점에 따라 검사 일정이 조정될 수 있어요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH231 CH242
        """,
    ),
    (
        "검사 전 최소 8시간 금식해 주세요. 맑은 물은 검사 2시간 전까지 소량 드실 수 있어요. "
        "검사 당일에는 흡연을 피해 주세요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요. "
        "아스피린, 와파린, 클로피도그렐 등 혈액을 묽게 하는 약을 드신다면 미리 알려 주시고, 중단 "
        "여부는 담당 의사와 상의해 주세요. 마운자로, 위고비 등 GLP-1 계열 약물을 쓰신다면 예약"
        " 시 약물명과 마지막 투여일을 알려 주세요. 투여 시점에 따라 검사 일정이 조정될 수 있어요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH238 CH241
        """,
    ),
    (
        "검사 전 최소 8시간 금식해 주세요. 맑은 물은 검사 2시간 전까지 소량 드실 수 있어요. "
        "검사 당일에는 흡연을 피해 주세요. 산소포화도 측정을 위해 양손 엄지와 검지의 "
        "네일아트·인조손톱을 제거해 주세요. 보호자와 함께 오시고, 검사 당일 운전은 피해 주세요. "
        "검사 당일 혈압이 높으면 안정 후 다시 측정하며, 의료진 판단에 따라 검사가 연기될 수 "
        "있어요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요. "
        "아스피린, 와파린, 클로피도그렐 등 혈액을 묽게 하는 약을 드신다면 미리 알려 주시고, 중단 "
        "여부는 담당 의사와 상의해 주세요. 마운자로, 위고비 등 GLP-1 계열 약물을 쓰신다면 예약"
        " 시 약물명과 마지막 투여일을 알려 주세요. 투여 시점에 따라 검사 일정이 조정될 수 있어요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH239
        """,
    ),
    (
        "검사 약 1시간 전부터 물을 마시고, 검사 전까지 소변을 참아 방광을 채워 주세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH266 CH269 CH588 CH589
        """,
    ),
    (
        "검사 전 최소 8시간 금식해 주세요. 물은 검사 2시간 전까지 드실 수 있어요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH267 CH268 CH273 CH504 CH669
        """,
    ),
    (
        "조영제를 쓸 수 있는 검사예요. 검사 3시간 전부터 금식해 주세요(물은 드실 수 있어요). "
        "신장 질환이나 조영제 알레르기가 있다면 미리 알려 주세요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH278 CH279 CH281 CH284 CH285 CH286 CH287 CH288 CH289 CH294 CH295 CH296
            CH527
        """,
    ),
    (
        "검사 6시간 전부터 금식해 주세요(당이 없는 물은 드실 수 있어요). 검사 전날부터 무리한 "
        "운동은 피해 주세요. 당뇨가 있다면 혈당 관리와 약 복용 방법을 병원과 미리 상의해 주세요.\n\n"
        "혈압약은 검사 당일 아침 소량의 물과 함께 드세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH331 CH332 CH333
        """,
    ),
    (
        "심박동기 등 몸속 기기나 금속 삽입물이 있다면 검사 전 꼭 알려 주세요. 검사 6시간 전부터 "
        "금식해 주세요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH300 CH319 CH320 CH321 CH537
        """,
    ),
    (
        "심박동기 등 몸속 기기나 금속 삽입물이 있다면 검사 전 꼭 알려 주세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH301 CH302 CH303 CH304 CH305 CH306 CH307 CH308 CH309 CH313 CH314 CH316
            CH317 CH318 CH322 CH323 CH324 CH325 CH326 CH327 CH328 CH329 CH330 CH535
            CH536
        """,
    ),
    (
        "검사 1시간 전부터는 흡연을 피해 주세요. 흡입기는 종류에 따라 검사 전 사용을 멈춰야 할 수"
        " 있으니 병원과 미리 확인해 주세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH61
        """,
    ),
    (
        "검사 당일에는 가슴과 겨드랑이에 데오도란트, 파우더, 로션을 바르지 말아 주세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH255 CH264
        """,
    ),
    (
        "측정 전 30분 동안 흡연, 카페인 섭취, 운동을 피하고 5분 정도 편안히 앉아 쉬어 주세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH34 CH33
        """,
    ),
    (
        "검사 전 8시간 금식해 주세요. 물은 드실 수 있어요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH164
        """,
    ),
    (
        "검사 전 12시간 금식해 주세요. 물은 드실 수 있어요.\n\n"
        "검사 당일 아침에는 먹는 당뇨약을 드시지 마세요. 인슐린을 쓰신다면 용량 조절이 필요할 수 "
        "있으니 병원과 미리 상의해 주세요. 혈압약은 검사 당일 아침 소량의 물과 함께 드세요.\n\n"
        "검사 예약 전 현재 복용 중인 약물, 기저질환, 알레르기, 임신 가능성 및 건강상 특이사항을 "
        "반드시 알려주세요.",
        """
            CH129 CH131 CH130 CH132
        """,
    ),
]

# 추적 주기(개월)마다 안내를 먼저 보내는 일수
LEAD_DAYS = {0: 0, 1: 0, 3: 14, 6: 14, 12: 45}

# (등급별 추적 주기(개월), 검사 코드). 0 은 즉시다
CYCLES = [
    (
        {"LOW": 12, "MEDIUM": 12, "HIGH": 0},
        """
            CH230 CH231 CH238 CH239 CH241 CH242 CH265 CH266 CH269 CH271 CH273 CH504
            CH669 CH277 CH279 CH287 CH289 CH294 CH296 CH527 CH529 CH530 CH532 CH533
            CH534 CH587 CH300 CH307 CH308 CH309 CH313 CH314 CH316 CH317 CH318 CH319
            CH322 CH323 CH324 CH329 CH535 CH536 CH537 CH150 CH151 CH152 CH153 CH154
            CH155 CH157 CH156 CH158 CH159 CH61
        """,
    ),
    (
        {"LOW": 12, "MEDIUM": 6, "HIGH": 0},
        """
            CH267 CH268 CH270 CH272 CH274 CH588 CH589 CH590 CH704 CH275 CH278 CH280
            CH281 CH282 CH283 CH284 CH285 CH286 CH288 CH290 CH291 CH292 CH293 CH295
            CH297 CH298 CH299 CH331 CH332 CH333 CH528 CH531 CH675 CH301 CH302 CH303
            CH304 CH305 CH306 CH320 CH321 CH325 CH326 CH327 CH328 CH330 CH262 CH263
            CH255 CH264 CH123 CH164 CH161
        """,
    ),
    (
        {"LOW": 12, "MEDIUM": 6, "HIGH": 3},
        """
            CH276 CH129 CH131 CH130 CH132 CH385 CH18 CH387 CH712
        """,
    ),
    (
        {"LOW": 12, "MEDIUM": 6, "HIGH": 1},
        """
            CH34 CH33
        """,
    ),
    (
        {"LOW": 12, "MEDIUM": 12, "HIGH": 3},
        """
            CH17
        """,
    ),
]


async def fill(apps, schema_editor):
    small_checkup_model = apps.get_model("models", "SmallCheckup")
    version_model = apps.get_model("models", "EvaluationDefaultTextVersion")
    text_model = apps.get_model("models", "EvaluationDefaultText")
    cycle_model = apps.get_model("models", "EvaluationCycle")

    # 검사항목을 아직 넣지 않은 DB 는 넣을 대상이 없다
    if not await small_checkup_model.exists():
        return

    # 문구나 주기가 없는 판정 항목은 확정할 수 없다. 판정 항목과 꼭 맞을 때만 넣는다
    ids = dict(await small_checkup_model.filter(is_evaluation_use=True).values_list("code", "id"))
    cycle_codes = {code for _, codes in CYCLES for code in codes.split()}
    if mismatched := sorted(ids.keys() ^ cycle_codes):
        raise RuntimeError(f"추적 주기의 검사가 판정 항목과 다르다: {', '.join(mismatched)}")

    version = await version_model.create(
        version=VERSION, published_at=datetime.now(UTC), description=VERSION_DESCRIPTION
    )
    texts = [(None, level, text) for level, text in COMMON_TEXTS.items()]
    texts += [
        (ids[code], level, text)
        for text, codes in DEDICATED_TEXTS
        for code in codes.split()
        for level in ("MEDIUM", "HIGH")
    ]
    await text_model.bulk_create(
        [
            text_model(version_id=version.id, small_checkup_id=small_checkup_id, level=level, text=text)
            for small_checkup_id, level, text in texts
        ]
    )
    await cycle_model.bulk_create(
        [
            cycle_model(
                small_checkup_id=ids[code],
                level=level,
                cycle_months=cycle_months,
                lead_days=LEAD_DAYS[cycle_months],
            )
            for cycles, codes in CYCLES
            for code in codes.split()
            for level, cycle_months in cycles.items()
        ]
    )


async def clear(apps, schema_editor):
    for name in ("EvaluationCycle", "EvaluationDefaultText", "EvaluationDefaultTextVersion"):
        await apps.get_model("models", name).all().delete()


class Migration(migrations.Migration):
    dependencies = [("models", "0023_evaluation_default_texts_and_cycles")]

    initial = False

    operations = [ops.RunPython(fill, clear)]
