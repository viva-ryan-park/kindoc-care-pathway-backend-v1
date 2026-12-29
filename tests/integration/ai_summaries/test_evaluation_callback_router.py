"""AI 유소견 판정 콜백 API 통합 테스트 — HTTP 요청부터 DB 까지."""

from typing import Any

import pytest
from httpx import AsyncClient

from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationState,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationState,
)
from tests.conftest import TEST_AI_CALLBACK_API_KEY
from tests.factories.accounts import PASSWORD, create_account
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_detail,
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
)
from tests.logins import post_login

_KEY_HEADERS = {"x-adoc-api-key": TEST_AI_CALLBACK_API_KEY}
_SUCCESS_URL = "/api/v1/result/evaluation/callback/success"
_FAILURE_URL = "/api/v1/result/evaluation/callback/failure"
_TRANSACTION_ID = "enq_20261221_0123456789abcdef0123456789abcdef"


async def _requested(
    evaluation_state: EvaluationState = EvaluationState.AI_PROCESSING,
    transaction_id: str | None = _TRANSACTION_ID,
) -> CheckupResultDispatch:
    """AI 판정을 요청한 진행 상태."""
    dispatch = await create_checkup_result_dispatch()
    dispatch.evaluation_state = evaluation_state
    dispatch.evaluation_transaction_id = transaction_id
    await dispatch.save()
    return dispatch


async def _result_key(dispatch: CheckupResultDispatch) -> str:
    return (await dispatch.checkup_result).result_key


async def _evaluations(dispatch_id: int) -> list[tuple[str, str | None, str | None, str | None]]:
    rows = (
        await CheckupResultEvaluation.filter(dispatch_id=dispatch_id)
        .select_related("small_checkup")
        .order_by("id")
    )
    return [(row.small_checkup.code, row.level, row.origin_value, row.fail_reason) for row in rows]


async def _evaluation_logs(dispatch_id: int) -> list[tuple[str, int | None]]:
    logs = await CheckupResultDispatchStateLog.filter(
        dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
    ).order_by("id")
    return [(log.state, log.account_id) for log in logs]


def _item(code: str, level: int | None = 3, **fields: Any) -> dict[str, Any]:
    return {"small_checkup_code": code, "level": level, "origin_value": "160", **fields}


async def test_success_callback_replaces_evaluations_and_returns_legacy_body(
    client: AsyncClient,
) -> None:
    dispatch = await _requested()
    result_key = await _result_key(dispatch)
    hdl = await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_small_checkup(code="CH2", is_evaluation_use=True)
    # 이전 판정에 있던 항목은 이번 판정에 없으면 남지 않는다
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=hdl)
    await create_checkup_result_evaluation(dispatch=dispatch)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": result_key,
            "transaction_id": _TRANSACTION_ID,
            "evaluations": [
                _item("CH1", 1, ai_ref_value="40 이상", ai_ref_unit="mg/dL"),
                _item("CH2", None, fail_reason="out_of_range"),
            ],
        },
        headers=_KEY_HEADERS,
    )

    # AI 서버가 받는 응답: envelope 없음, snake_case, 숫자 상태(3 = 분류 성공)·등급, 실패 사유 없음
    assert response.status_code == 201
    assert response.json() == {
        "result_key": result_key,
        "state": 3,
        "evaluations": [
            {
                "small_checkup_code": "CH1",
                "level": 1,
                "origin_value": "160",
                "ai_ref_value": "40 이상",
                "ai_ref_unit": "mg/dL",
            },
            {
                "small_checkup_code": "CH2",
                "level": None,
                "origin_value": "160",
                "ai_ref_value": None,
                "ai_ref_unit": None,
            },
        ],
    }
    assert await _evaluations(dispatch.id) == [
        ("CH1", EvaluationLevel.LOW, "160", None),
        ("CH2", None, "160", "out_of_range"),
    ]
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_SUCCESS
    # 시스템 처리라 관리자 수정 시각은 그대로다
    assert dispatch.evaluation_edited_at is None
    assert await _evaluation_logs(dispatch.id) == [("AI_SUCCESS", None)]


async def test_success_callback_all_items_failed_sets_failure(client: AsyncClient) -> None:
    dispatch = await _requested()
    await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_small_checkup(code="CH2", is_evaluation_use=True)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": await _result_key(dispatch),
            "evaluations": [_item("CH1", None), _item("CH2", None, fail_reason="")],
        },
        headers=_KEY_HEADERS,
    )

    # 4 = 분류실패. 판정 줄은 저장하고, 사유 없이 오면 ai_unresolved 다
    assert response.status_code == 201
    assert response.json()["state"] == 4
    assert [row[3] for row in await _evaluations(dispatch.id)] == [
        "ai_unresolved",
        "ai_unresolved",
    ]
    assert await _evaluation_logs(dispatch.id) == [("AI_FAILURE", None)]


async def test_success_callback_empty_list_sets_success_and_clears_rows(
    client: AsyncClient,
) -> None:
    dispatch = await _requested()
    await create_checkup_result_evaluation(dispatch=dispatch)

    response = await client.post(
        _SUCCESS_URL,
        json={"result_key": await _result_key(dispatch), "evaluations": []},
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert response.json()["state"] == 3
    assert response.json()["evaluations"] == []
    assert await _evaluations(dispatch.id) == []


async def test_success_callback_duplicate_code_keeps_last(client: AsyncClient) -> None:
    dispatch = await _requested()
    await create_small_checkup(code="CH1", is_evaluation_use=True)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": await _result_key(dispatch),
            "evaluations": [_item("CH1", 1), _item("CH1", 2)],
        },
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert [item["level"] for item in response.json()["evaluations"]] == [2]
    assert await _evaluations(dispatch.id) == [("CH1", EvaluationLevel.MEDIUM, "160", None)]


async def test_success_callback_unknown_fail_reason_is_cut_and_saved(client: AsyncClient) -> None:
    dispatch = await _requested()
    await create_small_checkup(code="CH1", is_evaluation_use=True)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": await _result_key(dispatch),
            "evaluations": [_item("CH1", None, fail_reason="x" * 60)],
            "unknown": "무시한다",
        },
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert await _evaluations(dispatch.id) == [("CH1", None, "160", "x" * 50)]


@pytest.mark.parametrize(
    ("evaluation_state", "transaction_id"),
    [
        # AI 서버가 요청 번호를 보내지 않으면 확인하지 않는다
        (EvaluationState.AI_PROCESSING, None),
        (EvaluationState.REGISTERED, _TRANSACTION_ID),
        (EvaluationState.AI_FAILURE, _TRANSACTION_ID),
    ],
)
async def test_success_callback_before_confirm_is_saved(
    client: AsyncClient, evaluation_state: EvaluationState, transaction_id: str | None
) -> None:
    dispatch = await _requested(evaluation_state)
    await create_small_checkup(code="CH1", is_evaluation_use=True)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": await _result_key(dispatch),
            "transaction_id": transaction_id,
            "evaluations": [_item("CH1")],
        },
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert response.json()["state"] == 3
    assert len(await _evaluations(dispatch.id)) == 1


async def test_success_callback_without_stored_transaction_id_is_saved(
    client: AsyncClient,
) -> None:
    dispatch = await _requested(transaction_id=None)
    await create_small_checkup(code="CH1", is_evaluation_use=True)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": await _result_key(dispatch),
            "transaction_id": _TRANSACTION_ID,
            "evaluations": [_item("CH1")],
        },
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert response.json()["state"] == 3


@pytest.mark.parametrize("url", [_SUCCESS_URL, _FAILURE_URL])
async def test_callback_stale_transaction_returns_201_and_changes_nothing(
    client: AsyncClient, url: str
) -> None:
    dispatch = await _requested(EvaluationState.AI_PROCESSING)
    await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_checkup_result_evaluation(dispatch=dispatch)

    response = await client.post(
        url,
        json={
            "result_key": await _result_key(dispatch),
            "transaction_id": "enq_20261220_ffffffffffffffffffffffffffffffff",
            "evaluations": [_item("CH1")],
        },
        headers=_KEY_HEADERS,
    )

    # 오래된 요청의 콜백은 버린다. 오류를 주면 AI 서버가 다시 보낸다
    assert response.status_code == 201
    assert response.json() == {
        "result_key": await _result_key(dispatch),
        "state": 2,
        "evaluations": None,
    }
    assert len(await _evaluations(dispatch.id)) == 1
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING
    assert await _evaluation_logs(dispatch.id) == []


@pytest.mark.parametrize(
    ("evaluation_state", "legacy_state"),
    [
        (EvaluationState.AI_CONFIRM, 5),
        (EvaluationState.SENDING, 6),
        (EvaluationState.ALL_SENT, 7),
    ],
)
async def test_success_callback_after_confirm_returns_stored_and_changes_nothing(
    client: AsyncClient, evaluation_state: EvaluationState, legacy_state: int
) -> None:
    dispatch = await _requested(evaluation_state)
    hdl = await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=hdl)
    await create_small_checkup(code="CH2", is_evaluation_use=True)

    response = await client.post(
        _SUCCESS_URL,
        json={"result_key": await _result_key(dispatch), "evaluations": [_item("CH2", 1)]},
        headers=_KEY_HEADERS,
    )

    # 사람이 확정한 판정을 덮지 않는다. 저장된 판정을 돌려준다
    assert response.status_code == 201
    assert response.json()["state"] == legacy_state
    assert response.json()["evaluations"] == [
        {
            "small_checkup_code": "CH1",
            "level": 3,
            "origin_value": "160",
            "ai_ref_value": "100 미만",
            "ai_ref_unit": "mg/dL",
        }
    ]
    assert await _evaluations(dispatch.id) == [("CH1", EvaluationLevel.HIGH, "160", None)]
    assert await _evaluation_logs(dispatch.id) == []


async def test_success_callback_unknown_small_checkup_returns_legacy_404(
    client: AsyncClient,
) -> None:
    dispatch = await _requested()
    await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_checkup_result_evaluation(dispatch=dispatch)

    response = await client.post(
        _SUCCESS_URL,
        json={
            "result_key": await _result_key(dispatch),
            "evaluations": [_item("CH1"), _item("CH999")],
        },
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 404
    assert response.json() == {
        "status": 404,
        "msg": "소검사를 찾을 수 없습니다.",
        "detail": "소검사 정보를 찾을 수 없습니다: ['CH999']",
        "code": "4040012",
    }
    # 아무것도 바꾸지 않는다
    assert len(await _evaluations(dispatch.id)) == 1
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING


@pytest.mark.parametrize("url", [_SUCCESS_URL, _FAILURE_URL])
async def test_callback_unknown_result_key_returns_legacy_404(
    client: AsyncClient, url: str
) -> None:
    response = await client.post(
        url,
        json={"result_key": "no-such-key", "evaluations": []},
        headers=_KEY_HEADERS,
    )

    # 실패 콜백도 성공 콜백과 같이 404 다
    assert response.status_code == 404
    assert response.json() == {
        "status": 404,
        "msg": "검진결과를 찾을 수 없습니다.",
        "detail": "검진결과 KEY: no-such-key",
        "code": "4040047",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"evaluations": []},
        {"result_key": "k", "evaluations": [_item("CH1", 4)]},
        {"result_key": "k", "evaluations": [{"small_checkup_code": "CH1", "level": 1}]},
        {"result_key": "k" * 37, "evaluations": []},
    ],
)
async def test_success_callback_bad_body_returns_legacy_422(
    client: AsyncClient, body: dict[str, Any]
) -> None:
    response = await client.post(_SUCCESS_URL, json=body, headers=_KEY_HEADERS)

    assert response.status_code == 422
    assert list(response.json()) == ["detail"]


@pytest.mark.parametrize("url", [_SUCCESS_URL, _FAILURE_URL])
@pytest.mark.parametrize(
    "headers",
    [{}, {"x-adoc-api-key": "wrong"}, {"x-adoc-api-key": ""}],
    ids=["no-key", "wrong-key", "empty-key"],
)
async def test_callback_without_right_key_returns_legacy_401(
    client: AsyncClient, url: str, headers: dict[str, str]
) -> None:
    dispatch = await _requested()

    response = await client.post(
        url,
        json={"result_key": await _result_key(dispatch), "evaluations": []},
        headers=headers,
    )

    assert response.status_code == 401
    assert response.json()["code"] == "4010001"
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING


async def test_callback_with_admin_token_returns_401(client: AsyncClient) -> None:
    # 관리자 토큰으로는 콜백을 부를 수 없다
    dispatch = await _requested()
    account = await create_account(account_role=AccountRole.ADMIN)
    login = await post_login(client, json={"email": account.email, "password": PASSWORD})

    response = await client.post(
        _SUCCESS_URL,
        json={"result_key": await _result_key(dispatch), "evaluations": []},
        headers={"Authorization": f"Bearer {login.json()['data']['accessToken']}"},
    )

    assert response.status_code == 401
    assert response.json()["code"] == "4010001"
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_PROCESSING


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", "/api/v1/follow-up-reports"),
        ("GET", "/api/v1/accounts"),
        ("POST", "/api/v1/checkup-results"),
    ],
)
async def test_callback_key_on_other_api_returns_401(
    client: AsyncClient, method: str, url: str
) -> None:
    # 콜백 키로는 콜백 밖의 API 를 부를 수 없다
    response = await client.request(method, url, headers=_KEY_HEADERS)

    assert response.status_code == 401


@pytest.mark.parametrize(
    "evaluation_state", [EvaluationState.REGISTERED, EvaluationState.AI_PROCESSING]
)
async def test_failure_callback_without_target_items_sets_failure(
    client: AsyncClient, evaluation_state: EvaluationState
) -> None:
    dispatch = await _requested(evaluation_state)

    response = await client.post(
        _FAILURE_URL,
        json={
            "result_key": await _result_key(dispatch),
            "transaction_id": _TRANSACTION_ID,
            "error_message": "판정 실패",
        },
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert response.json() == {
        "result_key": await _result_key(dispatch),
        "state": 4,
        "evaluations": None,
    }
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == EvaluationState.AI_FAILURE
    assert await _evaluation_logs(dispatch.id) == [("AI_FAILURE", None)]


async def test_failure_callback_restores_judgment_of_current_values(client: AsyncClient) -> None:
    # 값이 그대로면 앞 판정을 쓰므로 AI 처리 실패여도 분류 성공이다
    dispatch = await _requested()
    checkup = await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_checkup_result_detail(
        checkup_result=await dispatch.checkup_result, small_checkup=checkup, value="160"
    )
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=checkup)

    response = await client.post(
        _FAILURE_URL, json={"result_key": await _result_key(dispatch)}, headers=_KEY_HEADERS
    )

    assert response.json()["state"] == 3
    assert await _evaluations(dispatch.id) == [("CH1", EvaluationLevel.HIGH, "160", None)]


@pytest.mark.parametrize(
    ("evaluation_state", "legacy_state"),
    [
        (EvaluationState.AI_SUCCESS, 3),
        (EvaluationState.AI_FAILURE, 4),
        (EvaluationState.AI_CONFIRM, 5),
        (EvaluationState.SENDING, 6),
        (EvaluationState.ALL_SENT, 7),
    ],
)
async def test_failure_callback_after_classified_changes_nothing(
    client: AsyncClient, evaluation_state: EvaluationState, legacy_state: int
) -> None:
    dispatch = await _requested(evaluation_state)

    response = await client.post(
        _FAILURE_URL, json={"result_key": await _result_key(dispatch)}, headers=_KEY_HEADERS
    )

    assert response.status_code == 201
    assert response.json() == {
        "result_key": await _result_key(dispatch),
        "state": legacy_state,
        "evaluations": None,
    }
    await dispatch.refresh_from_db()
    assert dispatch.evaluation_state == evaluation_state
    assert await _evaluation_logs(dispatch.id) == []


async def test_success_callback_with_confirmed_item_changes_nothing(client: AsyncClient) -> None:
    # 검사 하나라도 확정했으면 유소견 상태가 분류 성공이어도 덮지 않는다
    dispatch = await _requested(EvaluationState.AI_SUCCESS)
    checkup = await create_small_checkup(code="CH1", is_evaluation_use=True)
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=checkup)
    await CheckupResultEvaluationState.create(
        dispatch=dispatch, small_checkup=checkup, review_status=EvaluationReviewStatus.CONFIRMED
    )

    response = await client.post(
        _SUCCESS_URL,
        json={"result_key": await _result_key(dispatch), "evaluations": [_item("CH1", 1)]},
        headers=_KEY_HEADERS,
    )

    assert response.status_code == 201
    assert response.json()["state"] == 3
    assert [item["level"] for item in response.json()["evaluations"]] == [3]
    assert await _evaluations(dispatch.id) == [("CH1", EvaluationLevel.HIGH, "160", None)]
    assert await _evaluation_logs(dispatch.id) == []
