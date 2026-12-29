# 에러 처리

에러를 **어디서 던지고**, 클라이언트에게 **어떤 모양으로 나가는지**를 설명한다. 규칙 목록은 규약 §5,
배경은 [ADR 0005](../decisions/0005-예외-계층.md).

## 한 줄 요약

> service 가 도메인 예외를 던진다 → 예외 핸들러가 `ApiResponse` 에러 모양으로 바꾼다.
> router 는 `try/except` 하지 않고, 아무도 `HTTPException` 을 쓰지 않는다.

## 응답 모양 `[팀 계약]`

AI 서버 콜백(아래)을 뺀 모든 에러가 같은 모양이다. 클라이언트는 `error.code` 로 분기한다.

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "c0a8…"},
  "success": false,
  "data": null,
  "error": {
    "code": "CENTER_NOT_OPERATING",
    "message": "운영하지 않는 센터입니다.",
    "details": null
  }
}
```

| 필드 | 내용 |
|---|---|
| `code` | 에러를 구분하는 문자열 (`UPPER_SNAKE_CASE`). 클라이언트는 이 값으로 분기한다 — 문구로 분기하면 문구를 고칠 때마다 화면이 깨진다 |
| `message` | 사용자에게 그대로 보여 줄 수 있는 한국어 문장. 내부 정보(쿼리, 스택)는 넣지 않는다 |
| `details` | 검증 오류의 필드 위치 등 구조화된 정보 |

## 예외 계층 — `core/exceptions.py`

```
ApiError
├── RequestError (4xx)            클라이언트가 고쳐야 하는 오류
│   ├── BadRequestError 400
│   ├── UnauthorizedError 401
│   ├── ForbiddenError 403
│   ├── NotFoundError 404
│   ├── MethodNotAllowedError 405
│   ├── ConflictError 409         중복, 사용 중이라 삭제 불가
│   └── BusinessRuleError 422     입력은 맞지만 규칙상 안 됨
└── ServerError (5xx)             서버가 고쳐야 하는 오류 — ERROR 로그에 남는다
    ├── InternalServerError 500
    ├── BadGatewayError 502       외부 연동이 잘못된 응답을 줌
    └── GatewayTimeoutError 504   외부 연동 시간 초과
```

## 도메인 예외 만들기 — `<domain>/exceptions.py`

위 계층을 상속하고 `code` 와 `message` 를 고정한다. 이름은 `<대상><상황>Error`.

```python
# checkup_centers/exceptions.py
class CheckupCenterNotFoundError(NotFoundError):
    code = "CENTER_NOT_FOUND"
    message = "센터를 찾을 수 없습니다."


class CenterNotOperatingError(BusinessRuleError):
    code = "CENTER_NOT_OPERATING"
    message = "운영하지 않는 센터입니다."
```

어느 부모를 고를지 헷갈리면:

| 상황 | 부모 | 예시 코드 |
|---|---|---|
| 찾는 대상이 없다 | `NotFoundError` | `CENTER_NOT_FOUND` |
| 같은 코드가 이미 있다, 사용 중이라 지울 수 없다 | `ConflictError` | `CENTER_CODE_DUPLICATED`, `CENTER_IN_USE` |
| 로그인은 했지만 할 수 없는 일이다 | `ForbiddenError` | `CENTER_ACCESS_DENIED`, `MEMO_DELETE_DENIED` |
| 형식은 맞지만 지금 상태로는 안 된다 | `BusinessRuleError` | `CENTER_NOT_OPERATING` |
| 외부 서비스가 실패했다 | `BadGatewayError` | AI 서버가 재판정 요청을 받지 못함 (`AiEvaluationRequestFailedError`) |
| 형식 자체가 틀렸다 | 대부분 요청 스키마의 검증으로 충분하다 (400 `VALIDATION_ERROR`) | — |

## 레이어별로 하는 일

### repository — 없으면 `None`

```python
async def get_checkup_center(self, center_id: int) -> CheckupCenter | None:
    return await CheckupCenter.get_or_none(id=center_id).select_related("hospital_category", "group")
```

"없음"이 오류인지는 repository 가 정하지 않는다. 중복 확인처럼 없는 게 정상인 경우도 있기 때문이다.

### service — 예외를 던진다

```python
center = await self.repository.get_checkup_center(center_id)
if center is None:
    raise CheckupCenterNotFoundError()
```

### service — DB 제약 위반을 도메인 예외로 바꾼다

코드 중복이나 "사용 중이라 삭제 불가"는 **DB 제약(unique, FK)이 막게 하고** 그 예외를 바꾼다.
먼저 조회해서 확인하는 것만으로는 동시에 들어온 두 요청이 모두 확인을 통과할 수 있다.
센터 등록처럼 먼저 조회하더라도 `IntegrityError` 를 함께 처리한다.

```python
# checkup_centers/service.py — 센터 삭제
try:
    async with in_transaction(DEFAULT_CONNECTION):
        ...
        await self.repository.delete_checkup_center(center)
        await self._record(AuditAction.CENTER_DELETED, ...)
except IntegrityError as error:
    raise CenterInUseError() from error   # 계정이나 검진 결과가 붙어 있으면 FK 가 삭제를 막는다
```

`from error` 를 붙여 원래 예외를 남긴다. 로그와 디버깅에서 원인을 볼 수 있다.

### router — 아무것도 하지 않는다

router 에 `try/except` 를 쓰지 않는다. 예외는 그대로 올라가 핸들러가 처리한다.

## 핸들러가 자동으로 하는 일

| 예외 | 응답 | 로그 |
|---|---|---|
| `RequestError` 하위 (4xx) | 그 상태 코드와 `code`·`message` | 남기지 않는다 (예상한 실패) |
| 요청 검증 실패 | 400 `VALIDATION_ERROR`, `details` 에 위치·메시지·종류. **요청 값은 되돌려 보내지 않는다** | 남기지 않는다 |
| 없는 경로·메서드 | 404 `NOT_FOUND`, 405 `METHOD_NOT_ALLOWED` | 남기지 않는다 |
| `RefreshCookieClearedError` 하위 (로그인 연장 실패, 401·403) | 다른 4xx 와 같고, 리프레시 토큰 쿠키도 지운다 (`main.py` 에 따로 등록) | 남기지 않는다 |
| `ServerError` 하위 (5xx) | 그 상태 코드, 일반 문구 | ERROR 로그 하나 (`code` 포함) |
| 그 밖의 모든 예외 (버그) | 500 `INTERNAL_SERVER_ERROR`, 일반 문구. 예외 메시지는 응답에 넣지 않는다 | ERROR 로그 하나 |

AI 서버가 부르는 콜백(`/result/evaluation/callback/…`)은 예외다. AI 서버와 맞춘 숫자 코드와 본문으로 응답한다
(`integrations/innerpink/callbacks.py`, [ADR 0022](../decisions/0022-AI-서버-콜백은-기존-모양.md)).

5xx 의 ERROR 로그에는 예외 내용(스택)과 `request_id` 가 함께 남는다. 고객이 문의할 때 응답의 `requestId` 를
알려 주면 로그에서 바로 찾을 수 있다.

## 하지 않는 것

```python
# ❌ HTTPException — 응답 모양이 다르고, service 를 서버 명령이나 발송 작업에서 부를 때도 HTTP 예외가 나온다
raise HTTPException(status_code=404, detail="not found")

# ❌ 숫자 코드, 외부 코드 표 — 뜻을 알려면 표를 찾아야 한다
raise ApiError(code="4040004")

# ❌ 예외를 삼키고 문자열만 남기기 — 스택이 사라진다
except InnerpinkRequestError as error:
    logger.error(str(error))

# ✅ 도메인 예외로 바꿔 던지기 — 원래 예외가 남는다
except InnerpinkRequestError as error:
    raise AiEvaluationRequestFailedError(details=[{"checkupResultId": checkup_result_id}]) from error

# ✅ 한 건이 실패해도 나머지를 계속해야 하면 스택과 함께 남기기
except Exception:
    logger.opt(exception=True).error("evaluation_send_register_failed", schedule_id=schedule.id)
```
