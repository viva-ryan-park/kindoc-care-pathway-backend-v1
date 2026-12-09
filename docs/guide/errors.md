# 에러 처리

에러를 **어디서 던지고**, 클라이언트에게 **어떤 모양으로 나가는지**를 설명한다. 규칙 목록은 규약 §5,
배경은 [ADR 0005](../decisions/0005-예외-계층.md).

## 한 줄 요약

> service 가 도메인 예외를 던진다 → 예외 핸들러가 `ApiResponse` 에러 모양으로 바꾼다.
> router 는 `try/except` 하지 않고, 아무도 `HTTPException` 을 쓰지 않는다.

## 응답 모양 `[팀 계약]`

모든 에러가 같은 모양이다. 클라이언트는 `error.code` 로 분기한다.

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "c0a8…"},
  "success": false,
  "data": null,
  "error": {
    "code": "PRODUCT_CATEGORY_INACTIVE",
    "message": "사용하지 않는 카테고리에는 상품을 등록할 수 없습니다.",
    "trackingId": null,
    "details": null
  }
}
```

| 필드 | 내용 |
|---|---|
| `code` | 에러를 구분하는 문자열 (`UPPER_SNAKE_CASE`). 클라이언트는 이 값으로 분기한다 — 문구로 분기하면 문구를 고칠 때마다 앱이 깨진다 |
| `message` | 사용자에게 그대로 보여 줄 수 있는 한국어 문장. 내부 정보(쿼리, 스택)는 넣지 않는다 |
| `trackingId` | 5xx 일 때 Sentry 이벤트 ID. 고객 문의를 Sentry 이벤트로 바로 찾는다 |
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
└── ServerError (5xx)             서버가 고쳐야 하는 오류 — 로그와 Sentry 에 남는다
    ├── InternalServerError 500
    ├── BadGatewayError 502       외부 연동이 잘못된 응답을 줌
    └── GatewayTimeoutError 504   외부 연동 시간 초과
```

## 도메인 예외 만들기 — `<domain>/exceptions.py`

위 계층을 상속하고 `code` 와 `message` 를 고정한다. 이름은 `<대상><상황>Error`.

```python
# products/exceptions.py
class ProductNotFoundError(NotFoundError):
    code = "PRODUCT_NOT_FOUND"
    message = "상품을 찾을 수 없습니다."


class ProductCategoryInactiveError(BusinessRuleError):
    code = "PRODUCT_CATEGORY_INACTIVE"
    message = "사용하지 않는 카테고리에는 상품을 등록할 수 없습니다."
```

어느 부모를 고를지 헷갈리면:

| 상황 | 부모 | 예시 코드 |
|---|---|---|
| 찾는 대상이 없다 | `NotFoundError` | `PRODUCT_NOT_FOUND` |
| 같은 이름이 이미 있다, 사용 중이라 지울 수 없다 | `ConflictError` | `PRODUCT_CATEGORY_NAME_DUPLICATED`, `PRODUCT_CATEGORY_IN_USE` |
| 형식은 맞지만 지금 상태로는 안 된다 | `BusinessRuleError` | `PRODUCT_CATEGORY_INACTIVE` |
| 형식 자체가 틀렸다 | 대부분 요청 스키마의 검증으로 충분하다 (400 `VALIDATION_ERROR`) | — |

## 레이어별로 하는 일

### repository — 없으면 `None`

```python
async def get_product(self, product_id: int) -> Product | None:
    return await Product.get_or_none(id=product_id).select_related("category")
```

"없음"이 오류인지는 repository 가 정하지 않는다. 중복 확인처럼 없는 게 정상인 경우도 있기 때문이다.

### service — 예외를 던진다

```python
product = await self.repository.get_product(product_id)
if product is None:
    raise ProductNotFoundError()
```

### service — DB 제약 위반을 도메인 예외로 바꾼다

이름 중복이나 "사용 중이라 삭제 불가"는 먼저 조회해서 확인하지 않고 **DB 제약(unique, FK)에 맡긴 뒤** 예외를 바꾼다.
먼저 조회하면 동시에 들어온 두 요청이 모두 확인을 통과할 수 있다.

```python
# product_categories/service.py
try:
    await self.repository.delete_product_category(product_category)
except IntegrityError as error:
    raise ProductCategoryInUseError() from error   # 상품이 가리키고 있으면 FK 가 삭제를 막는다
```

`from error` 를 붙여 원래 예외를 남긴다. 로그와 디버깅에서 원인을 볼 수 있다.

### router — 아무것도 하지 않는다

router 에 `try/except` 를 쓰지 않는다. 예외는 그대로 올라가 핸들러가 처리한다.

## 핸들러가 자동으로 하는 일

| 예외 | 응답 | 로그·Sentry |
|---|---|---|
| `RequestError` 하위 (4xx) | 그 상태 코드와 `code`·`message` | 남기지 않는다 (예상한 실패) |
| 요청 검증 실패 | 400 `VALIDATION_ERROR`, `details` 에 위치·메시지·종류. **요청 값은 되돌려 보내지 않는다** | 남기지 않는다 |
| 없는 경로·메서드 | 404 `NOT_FOUND`, 405 `METHOD_NOT_ALLOWED` | 남기지 않는다 |
| `ServerError` 하위 (5xx) | 그 상태 코드, 일반 문구, `trackingId` | ERROR 로그와 Sentry 이벤트 하나 |
| 그 밖의 모든 예외 (버그) | 500 `INTERNAL_SERVER_ERROR`, 일반 문구, `trackingId`. 예외 메시지는 응답에 넣지 않는다 | ERROR 로그와 Sentry 이벤트 하나 |

5xx 는 Sentry 에 먼저 보내고 그 이벤트 ID 를 응답의 `trackingId` 와 로그에 함께 남긴다. 고객이 문의할 때
`requestId` 나 `trackingId` 를 알려 주면 로그와 Sentry 에서 바로 찾을 수 있다.

## 하지 않는 것

```python
# ❌ HTTPException — 응답 모양이 팀 계약과 다르고, service 를 배치에서 부를 때도 HTTP 예외가 나온다
raise HTTPException(status_code=404, detail="not found")

# ❌ 숫자 코드, 외부 코드 표 — 뜻을 알려면 표를 찾아야 한다
raise ApiError(code="4040004")

# ❌ 예외를 삼키고 문자열만 남기기 — 스택이 사라진다
except PaymentError as error:
    logger.error(str(error))

# ✅ 남기고 다시 던지기
except PaymentError:
    logger.opt(exception=True).warning("payment_request_failed", order_id=order.id)
    raise
```
