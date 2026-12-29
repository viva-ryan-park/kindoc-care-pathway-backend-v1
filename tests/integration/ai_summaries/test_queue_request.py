"""AI 서버로 보내는 큐 등록·재등록 본문의 유소견 판정 값 통합 테스트."""

from typing import Any

from httpx import AsyncClient

from app.ai_summaries.repository import AiSummaryRepository
from app.db.models import SmallCheckupCriteria, SmallCheckupEvaluationRange
from app.enums.accounts import AccountRole
from app.enums.checkup_results import EvaluationLevel
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria
from tests.integration.conftest import FakeInnerpink
from tests.logins import post_login

_RESULT_URL = "/api/v1/checkup-results"


def _body(value: str) -> dict[str, Any]:
    return {
        "targetName": "홍길동",
        "targetGender": 1,
        "targetBirthday": "1980-01-02",
        "targetPhone": "01012345678",
        "isThirdParty": True,
        "centerCode": "H00007",
        "checkupType": "TOTAL",
        "checkupDate": "2026-12-01",
        "details": [
            {"smallCheckupCode": "CH164", "value": value},
            {"smallCheckupCode": "CH230", "value": "음성"},
            {"smallCheckupCode": "CH262", "value": "정상"},
            {"smallCheckupCode": "CH500", "value": "음성"},
        ],
        "hospitalSummary": None,
    }


async def _create_ranges(criteria: SmallCheckupCriteria, *, borderline_max: float) -> None:
    for level, minimum, maximum, keywords in (
        (EvaluationLevel.LOW, None, 100, ["정상"]),
        (EvaluationLevel.MEDIUM, 100, borderline_max, []),
        (EvaluationLevel.HIGH, borderline_max, None, []),
    ):
        await SmallCheckupEvaluationRange.create(
            small_checkup_criteria=criteria,
            evaluation_level=level,
            evaluation_male_min=minimum,
            evaluation_male_max=maximum,
            evaluation_female_min=None if minimum is None else minimum + 1,
            evaluation_female_max=None if maximum is None else maximum + 1,
            evaluation_keywords=keywords,
        )


async def test_queue_request_has_evaluation_values_and_ranges_of_saved_criteria(
    client: AsyncClient, innerpink: FakeInnerpink
) -> None:
    center = await create_checkup_center(code="H00007")
    glucose = await create_small_checkup(
        code="CH164",
        name="공복 혈당",
        is_evaluation_use=True,
        evaluation_name="공복혈당(FBS)",
        evaluation_group="당뇨병",
        evaluation_sub_group="공복혈당",
    )
    old_criteria = await create_small_checkup_criteria(small_checkup=glucose, is_active=False)
    await _create_ranges(old_criteria, borderline_max=120)
    criteria = await create_small_checkup_criteria(small_checkup=glucose)
    await _create_ranges(criteria, borderline_max=126)
    # 판정하지 않는 항목
    await create_small_checkup_criteria(
        small_checkup=await create_small_checkup(code="CH500"), detail_graph_type=5
    )
    # 판정 항목이지만 범위가 없는 항목
    await create_small_checkup_criteria(
        small_checkup=await create_small_checkup(code="CH230", is_evaluation_use=True),
        detail_graph_type=5,
    )
    # 글자로만 판정하는 항목
    x_ray_criteria = await create_small_checkup_criteria(
        small_checkup=await create_small_checkup(code="CH262", is_evaluation_use=True),
        detail_graph_type=5,
    )
    await SmallCheckupEvaluationRange.create(
        small_checkup_criteria=x_ray_criteria,
        evaluation_level=EvaluationLevel.MEDIUM,
        evaluation_keywords=["비활동성 폐결핵"],
    )
    account = await create_account(account_role=AccountRole.USER, center_id=center.id)
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['data']['accessToken']}"}

    created = await client.post(_RESULT_URL, json=_body("110"), headers=headers)
    assert created.status_code == 201, created.text
    checkup_result_id = created.json()["data"]["id"]
    updated = await client.put(
        f"{_RESULT_URL}/{checkup_result_id}", json=_body("111"), headers=headers
    )
    assert updated.status_code == 200, updated.text

    assert innerpink.paths() == ["/queue/enqueue", "/queue/re-enqueue"]
    names = ("level", "male_min", "male_max", "female_min", "female_max", "keywords")
    expected: list[tuple[object, ...]] = [
        ("normal", None, 100.0, None, 101.0, ["정상"]),
        ("borderline", 100.0, 126.0, 101.0, 127.0, []),
        ("abnormal", 126.0, None, 127.0, None, []),
    ]
    for index in range(2):
        assert innerpink.body(index)["criteria_included"] is True
        details = innerpink.body(index)["checkup_details"]
        assert {
            detail["small_checkup_code"]: detail["is_evaluation_use"] for detail in details
        } == {"CH164": True, "CH230": True, "CH262": True, "CH500": False}
        glucose_detail, *_, not_evaluated_detail = details
        assert glucose_detail["small_checkup_name"] == "공복 혈당"
        value_names = ("evaluation_name", "evaluation_group", "evaluation_sub_group")
        assert [glucose_detail[name] for name in value_names] == [
            "공복혈당(FBS)",
            "당뇨병",
            "공복혈당",
        ]
        # 판정하지 않는 항목도 칸은 있고 비어 있다
        assert [not_evaluated_detail[name] for name in value_names] == [None, None, None]
        ranges = {detail["small_checkup_code"]: detail["evaluation_ranges"] for detail in details}
        assert ranges == {
            "CH164": [dict(zip(names, values, strict=True)) for values in expected],
            "CH230": [],
            "CH262": [
                {
                    "level": "borderline",
                    "male_min": None,
                    "male_max": None,
                    "female_min": None,
                    "female_max": None,
                    "keywords": ["비활동성 폐결핵"],
                }
            ],
            "CH500": [],
        }


async def test_find_evaluation_ranges_without_criteria_returns_empty() -> None:
    await _create_ranges(await create_small_checkup_criteria(), borderline_max=126)

    assert await AiSummaryRepository().find_evaluation_ranges(set()) == []
