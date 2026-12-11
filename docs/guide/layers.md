# 레이어와 의존 방향

코드를 하는 일에 따라 층([레이어](glossary.md#layer))으로 나누고, 호출과 import 는 한쪽 방향으로만 한다.
이 문서는 **왜** 그렇게 하는지를 설명한다. 규칙 목록은 규약 §2, 결정의 배경은 [ADR 0008](../decisions/0008-모듈-경계와-의존-방향.md).

## 왜 나누나 — 응집도는 높이고 결합도는 낮춘다

- **응집도**: 한 가지 일에 관한 코드가 한곳에 모여 있는 정도. 높을수록 "어디를 고치면 되나"가 분명하다.
- **결합도**: 한 코드를 고칠 때 다른 코드가 함께 영향을 받는 정도. 낮을수록 "생각지 못한 곳이 깨지는" 일이 줄어든다.

둘이 부딪히면 결합도를 우선한다. 응집도가 낮으면 번거로운 정도로 끝나지만, 결합도가 높으면 장애가 된다
([응집도와 결합도](glossary.md#cohesion-coupling)).

## 도메인 안의 레이어

```
router  →  service  →  repository  →  db.models
```

| 레이어 | 하는 일 | 하지 않는 일 |
|---|---|---|
| router | 요청 받기, service 호출, `ok()` 로 감싸기 | 판단, 쿼리, `try/except` |
| service | 업무 규칙, 트랜잭션, 도메인 예외 | HTTP(`HTTPException`, `Request`), 쿼리 직접 호출 |
| repository | Tortoise 쿼리 | 업무 판단, 예외로 "없음" 표현 |
| db.models | 테이블 정의 | 로직, 도메인 import |

나누면 좋은 점:

- **판단이 한곳에 모인다.** "사용하지 않는 카테고리에는 상품을 넣을 수 없다"는 규칙은 `ProductService` 에만 있다.
  배치 작업이나 다른 도메인이 상품을 만들 때도 같은 service 를 부르므로 규칙을 건너뛸 수 없다.
- **쿼리가 한곳에 모인다.** 인덱스를 바꾸거나 N+1 을 고칠 때 repository 만 보면 된다.
- **테스트가 쉬워진다.** service 는 repository 를 가짜(mock)로 바꿔 DB 없이 규칙만 시험할 수 있다 ([테스트 작성](testing.md)).

### ❌ router 가 판단하고 쿼리한다

```python
@router.post("")
async def create_product(request: ProductCreateRequest) -> ApiResponse[ProductResponse]:
    category = await ProductCategory.get_or_none(id=request.category_id)
    if category is None or not category.is_active:
        raise HTTPException(status_code=422, detail="카테고리 확인")
    product = await Product.create(**request.model_dump())
    return ok(ProductResponse.model_validate(product))
```

- 규칙이 router 에 묻혀, 다른 진입점(배치, 다른 API)에서는 같은 확인을 다시 써야 한다.
- 에러 응답 모양이 팀 계약(`ApiResponse`)과 다르고, 없음(404)과 사용 안 함(422)을 구분하지 못한다.
- 카테고리 테이블을 상품 도메인이 직접 읽어, 카테고리 도메인의 규칙이 바뀌어도 알 수 없다.

### ✅ 지금 코드 (`products/`)

```python
# router — 넘기고 감싸기만
return ok(await service.create_product(request))

# service — 규칙. 카테고리는 카테고리 도메인에 물어본다
await self._ensure_category_available(request.category_id)
product = await self.repository.create_product(ProductCreateData(...))

# repository — 쿼리만
return await Product.create(category_id=data.category_id, ...)
```

## 패키지 사이의 방향 — 안쪽으로만

```
바깥   도메인 (product_categories/, products/, ...)
         │
중간   integrations/   db/models/   core/
         │
안쪽   enums/   lib/
```

import 는 바깥에서 안쪽으로만 한다. `core` 가 도메인을 import 하거나, `lib` 가 `core` 를 import 하면 안 된다.

- **잘 바뀌지 않는 쪽에 의존해야 안전하다.** `lib`, `enums`, `core` 는 거의 바뀌지 않는다. 모두가 여기에 의존해도
  파급이 작다. 반대로 `core` 가 도메인을 import 하면, 도메인 하나를 고칠 때 앱 전체가 영향을 받는다.
- **순환 import 가 생기지 않는다.** 방향이 하나면 원이 생길 수 없다. 파이썬의 순환 import 는 서버가 뜰 때에야
  터지고 원인을 찾기 어렵다 ([순환 import](glossary.md#circular-import)).

## 다른 도메인이 필요할 때

| 필요한 것 | 방법 | 예 |
|---|---|---|
| 다른 도메인의 **동작**·**확인** | 그 도메인의 service 를 주입받는다 (`dependencies.py`) | 상품 → `ProductCategoryService.get_product_category()` |
| 목록에 다른 테이블 값을 붙이기 | 내 repository 에서 조인한다 (읽기만) | 상품 목록의 카테고리 이름 (`select_related`) |
| 다른 도메인 테이블에 **쓰기** | 하지 않는다. 그 도메인 service 를 부른다 | — |
| 응답에 다른 도메인 정보 넣기 | 필요한 필드만 가진 **내 스키마**를 만든다 | `ProductCategorySummary {id, name}` |

다른 도메인의 repository 를 쓰지 않는 이유: 그 도메인의 service 에 있는 규칙(상태 확인, 캐시 무효화 등)을 건너뛴다.
다른 도메인의 응답 스키마를 품지 않는 이유: 그 API 에 필드가 추가되면 내 API 응답도 말없이 바뀐다.

반대로 **읽기·조인은 허용한다.** 상품 목록 20건의 카테고리 이름을 붙이려고 카테고리 service 를 20번 부르면
쿼리가 20번 더 나간다 ([N+1](glossary.md#n-plus-1)). 테이블 쓰기는 소유 도메인만 하고, 읽기는 조인으로 한다
([테이블 소유 도메인](glossary.md#table-owner)).

## 도구가 지킨다

규칙을 외우지 않아도 어기면 검사가 실패한다.

| 규칙 | 도구 | 실패하는 곳 |
|---|---|---|
| 패키지 방향 (`lib`·`enums`·`core`·`db.models`·`integrations` 가 바깥을 import 하지 않음), router 가 repository·모델을 직접 import 하지 않음 | import-linter (`pyproject.toml`) | `make lint` |
| 다른 도메인은 dependencies·service 로만, 다른 도메인의 repository·router 금지 (router 가 `auth` 의 로그인 확인을 쓰는 것만 예외) | 아키텍처 테스트 (`tests/architecture/`) | `make test` |

예를 들어 `products/service.py` 에 `from app.product_categories.repository import ...` 를 쓰면 이렇게 실패한다.

```
다른 도메인은 dependencies·service 를 통해서만 쓴다 (규약 §2):
app.products.service → app.product_categories.repository
```

도구로 못 잡는 것(모델 쿼리를 service 에서 부르기, 다른 도메인 테이블에 쓰기)은 리뷰로 지킨다.
