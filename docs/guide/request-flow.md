# 요청의 흐름

`POST /api/v1/products`(상품 등록) 요청 하나가 서버에 들어와서 응답이 나갈 때까지 어떤 코드를 지나는지 따라간다.
이 흐름을 한 번 따라가 보면 폴더 구조(규약 §1)와 레이어(규약 §2)가 왜 그렇게 나뉘었는지 보인다.

```
요청 ──▶ RequestContextMiddleware   요청 ID, 접속 IP, 로그 문맥, 접근 로그, 처리 못 한 예외 → 500
          │
          ▼
        FastAPI 라우팅 + 요청 검증    본문을 ProductCreateRequest 로 검증 (틀리면 400)
          │
          ▼
        dependencies               ProductService 를 조립해 넘긴다
          │
          ▼
        router   ── ok() ──────────▶ ApiResponse 로 감싼다
          │
          ▼
        service                    업무 규칙: 카테고리가 있나? 사용 중인가?
          │  └─▶ 다른 도메인 service (ProductCategoryService)
          ▼
        repository                 Tortoise 쿼리
          │
          ▼
        MySQL                      UTC 로 저장
```

예외가 나면 어느 단계에서든 위로 올라가, 예외 핸들러가 같은 모양의 에러 응답으로 바꾼다 (아래 "에러가 나면").

## 0. 앱이 뜰 때 — `main.py`

요청을 받기 전에 `create_app()` 이 앱을 조립한다. 이 함수는 **등록만** 한다.

```python
def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    app = FastAPI(..., lifespan=_lifespan)
    ...
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router)
    return app
```

- 설정은 `get_settings()` 한 곳에서만 읽는다 (환경 변수와 `.env`). 다른 곳에서 `os.environ` 을 읽지 않는다.
- `lifespan` 이 서버가 뜰 때 DB 연결 풀을 열고, 내려갈 때 닫는다. 연결마다 DB 세션 시간대를 UTC 로 맞춘다.
- `lifespan` 은 `worker.py` 의 유소견 알림톡 발송 작업도 함께 켜고 끈다. 요청과 상관없이 10분마다 돈다 ([ADR 0023](../decisions/0023-알림톡-발송은-API-서버-안의-작업.md)).
- `api_router`(`api.py`)가 `/api/v1` 아래에 도메인 라우터를 모은다. 새 도메인은 여기에 한 줄 추가한다.

## 1. 미들웨어 — `core/middleware.py`

모든 요청이 가장 먼저 지나는 곳이다.

- **요청 ID**: `X-Request-ID` 헤더가 있고 형식이 맞으면 그대로 쓰고, 아니면 새로 만든다. 응답 헤더와 응답 본문의
  `meta.requestId` 에 같은 값이 들어간다. 고객 문의가 오면 이 값으로 로그를 찾는다.
- **로그 문맥**: 요청을 처리하는 동안 남기는 모든 로그에 `request_id`, `method`, `path` 가 자동으로 붙는다.
  코드에서는 `logger.info("product_created", product_id=...)` 처럼 이벤트만 남기면 된다.
- **접근 로그**: 요청이 끝나면 `http_request` 로그 한 줄(상태 코드, 걸린 시간)을 남긴다.
- **처리하지 못한 예외**: 어디서도 잡지 못한 예외는 여기서 잡아 500 응답으로 바꾼다.

## 2. 라우팅과 요청 검증

FastAPI 가 경로에 맞는 함수(`products/router.py` 의 `create_product`)를 찾고, 요청 본문을 함수 인자의 타입으로 검증한다.

```python
async def create_product(
    request: ProductCreateRequest,
    service: Annotated[ProductService, Depends(get_product_service)],
) -> ApiResponse[ProductResponse]:
    return ok(await service.create_product(request))
```

- `ProductCreateRequest` 는 `RequestSchema` 를 상속해 정의하지 않은 필드가 오면 거절한다.
  가격에 `1.5` 가 오면(소수 불가) 함수가 실행되기도 전에 400 `VALIDATION_ERROR` 가 나간다.
- 시각 필드(`KstDatetime`)는 이 단계에서 UTC 로 바뀐다. 안쪽 코드는 UTC 만 다룬다.

## 3. 의존성 주입 — `products/dependencies.py`

`Depends(get_product_service)` 를 보고 FastAPI 가 service 를 만들어 넘긴다.

```python
def get_product_service(
    repository: Annotated[ProductRepository, Depends(get_product_repository)],
    product_category_service: Annotated[
        ProductCategoryService, Depends(get_product_category_service)
    ],
) -> ProductService:
    return ProductService(repository, product_category_service)
```

상품 service 는 카테고리를 확인해야 해서 **카테고리 도메인의 service** 를 주입받는다. 다른 도메인의 repository 는
쓰지 않는다 — 그 도메인의 규칙을 건너뛰게 되기 때문이다 ([레이어와 의존 방향](layers.md)).
테스트에서는 이 함수를 바꿔 끼워 가짜 객체를 넣을 수 있다.

## 4. router — 넘기고 감싸기만

router 는 판단하지 않는다. 요청을 service 에 넘기고, 결과를 `ok()` 로 감싼다.
`ok()` 가 팀 공통 응답 모양(`ApiResponse`)과 `meta.requestId` 를 채운다.

## 5. service — 업무 규칙

```python
async def create_product(self, request: ProductCreateRequest) -> ProductResponse:
    await self._ensure_category_available(request.category_id)
    product = await self.repository.create_product(ProductCreateData(...))
    return ProductResponse.model_validate(product)

async def _ensure_category_available(self, category_id: int) -> None:
    category = await self.product_category_service.get_product_category(category_id)
    if not category.is_active:
        raise ProductCategoryInactiveError()
```

- "없는 카테고리면 404, 사용하지 않는 카테고리면 422" 같은 **판단은 service 에서만** 한다.
- 규칙에 어긋나면 응답을 직접 만들지 않고 **예외를 던진다**. 응답으로 바꾸는 일은 예외 핸들러가 한다.
- 결과는 모델 그대로가 아니라 응답 스키마(`ProductResponse`)로 바꿔 돌려준다. 컬럼을 추가해도 API 응답이 몰래 바뀌지 않는다.

## 6. repository — 쿼리

```python
async def create_product(self, data: ProductCreateData) -> Product:
    product = await Product.create(category_id=data.category_id, name=data.name, ...)
    await product.fetch_related("category")
    return product
```

- Tortoise 쿼리는 repository 에서만 쓴다. service 가 `Product.filter()` 를 부르지 않는다.
- 응답에 카테고리 이름이 들어가므로 카테고리를 함께 가져온다. 목록 조회는 `select_related` 로 JOIN 해서
  상품 수와 상관없이 쿼리 두 번(개수 세기, 조회)으로 끝낸다 ([N+1](glossary.md#n-plus-1)).

## 7. 응답이 나갈 때

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "35aace8a…"},
  "success": true,
  "data": {
    "id": 1,
    "category": {"id": 5, "name": "암검진"},
    "price": "150000",
    "saleStartDate": "2026-11-01",
    "createdAt": "2026-11-05T09:22:07+09:00"
  },
  "error": null
}
```

- 시각은 JSON 으로 나갈 때만 KST(`+09:00`, 초 단위)로 바뀐다. 날짜만 있는 값(`saleStartDate`)은 바꾸지 않는다.
- 키 이름은 나갈 때 camelCase 가 된다. 코드 안에서는 `sale_start_date` 처럼 snake_case 다 (규약 §4).
- 금액(`Decimal`)은 정밀도를 지키려고 문자열로 나간다.
- 미들웨어가 응답 헤더에 `X-Request-ID` 를 붙이고, 접근 로그를 남긴다.

## 에러가 나면

| 어디서 | 예 | 응답 |
|---|---|---|
| 요청 검증 | 가격에 소수 | 400 `VALIDATION_ERROR`, `details` 에 필드 위치 |
| service 가 던진 도메인 예외 | 사용하지 않는 카테고리 | 422 `PRODUCT_CATEGORY_INACTIVE` |
| 다른 도메인 service 가 던진 예외 | 없는 카테고리 | 404 `PRODUCT_CATEGORY_NOT_FOUND` |
| 없는 경로, 지원하지 않는 메서드 | `DELETE /health` | 404 `NOT_FOUND`, 405 `METHOD_NOT_ALLOWED` |
| 처리하지 못한 예외 | 코드 버그 | 500 `INTERNAL_SERVER_ERROR`, 일반 문구만. ERROR 로그에 남기고 `requestId` 로 찾는다 |

모든 에러가 같은 `ApiResponse` 모양이다. 자세한 내용은 [에러 처리](errors.md).

## 더 읽기

- [레이어와 의존 방향](layers.md) — 왜 이렇게 나누는지
- [에러 처리](errors.md) — 예외를 어디서 어떻게 던지는지
- [새 도메인 만들기](new-domain.md) — 이 흐름을 내 도메인에 만들기
