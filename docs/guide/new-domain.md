# 새 도메인 만들기

예시 도메인을 복사해서 새 도메인을 만드는 순서다. 여기서는 "상품 리뷰(`product_reviews`)"를 만든다고 가정한다.

- 단순한 기준 정보(다른 도메인을 참조하지 않음) → `product_categories/` 를 복사한다.
- 다른 도메인을 참조·조인함 → `products/` 를 복사한다. 상품 리뷰는 상품을 참조하므로 이쪽이다.

## 0. 이름 정하기

| 대상 | 규칙 | 예 |
|---|---|---|
| 도메인 폴더, 모델 파일, enum 파일 | 복수형 snake_case, 셋 다 같은 이름 | `product_reviews/`, `db/models/product_reviews.py`, `enums/product_reviews.py` |
| 테이블 | 복수형 snake_case, `Meta.table` 에 항상 적는다 | `product_reviews` |
| URL | 복수형 kebab-case | `/api/v1/product-reviews` |
| 클래스 | 단수형 PascalCase | `ProductReview`, `ProductReviewService` |

파일 이름을 도메인 이름과 똑같이 맞추면, "리뷰 관련 파일"을 이름 하나로 모두 찾을 수 있다 (규약 §7).

## 1. 모델 — `db/models/product_reviews.py`

```python
class ProductReview(Model, BaseMixin):
    """상품 리뷰."""

    product: fields.ForeignKeyRelation[Product] = fields.ForeignKeyField(
        "models.Product", related_name="reviews", on_delete=fields.CASCADE
    )
    product_id: int
    rating = fields.IntField(description="별점 (1~5)")
    content = fields.TextField(description="내용")

    class Meta:
        table = "product_reviews"
```

- `BaseMixin` 이 `id`, `created_at`, `updated_at` 을 붙인다.
- 모든 필드에 `description` 을 단다. DB 컬럼 주석이 된다.
- 시각은 `DatetimeField`(UTC 저장), 날짜만 있으면 `DateField`, 금액은 `DecimalField` (규약 §9).
- enum 을 저장하면 `enums/product_reviews.py` 에 `StrEnum` 으로 만들고 `CharEnumField(..., max_length=20)` 로 저장한다.
  `max_length` 를 정하지 않으면 지금 가장 긴 값에 맞춰져, 값을 추가할 때 컬럼 변경이 필요해진다.

`db/models/__init__.py` 에 import 를 추가한다. 빠뜨리면 Tortoise 와 마이그레이션이 모델을 찾지 못한다.

```python
from app.db.models.product_reviews import ProductReview
```

## 2. 마이그레이션

```bash
make up
make makemigrations name=add_product_reviews
uv run tortoise sqlmigrate models 0003_add_product_reviews   # 만들어질 SQL 미리 보기
make migrate
```

SQL 을 꼭 읽어 본다 — 컬럼 타입, null 여부, 인덱스, FK 동작(`ON DELETE`). 생성된 파일은 손으로 고치지 않는다.
틀렸으면 파일을 지우고 모델을 고쳐 다시 만든다 (아직 커밋 전일 때만).

## 3. 도메인 폴더 — `products/` 를 복사

```bash
cp -r src/app/products src/app/product_reviews
```

파일 6개를 이 순서로 고친다. 안쪽(남이 의존하는 것)부터 고쳐야 import 오류가 적다.

| 순서 | 파일 | 고칠 것 |
|---|---|---|
| 1 | `exceptions.py` | `ProductReviewNotFoundError` 등. `code` 와 `message` 를 고정 ([에러 처리](errors.md)) |
| 2 | `schemas.py` | `…CreateRequest`(RequestSchema 상속), `…UpdateRequest`, `…ListQuery`, `…Response`, 전달용 `…CreateData`. 모든 필드에 `Field(description=...)` |
| 3 | `repository.py` | 쿼리. 없으면 `None`. 목록은 `paginate()`, 응답에 다른 테이블 값이 들어가면 `select_related` |
| 4 | `service.py` | 규칙과 예외. 다른 도메인이 필요하면 그 도메인 service 를 생성자로 받는다 |
| 5 | `dependencies.py` | `get_product_review_repository`, `get_product_review_service` |
| 6 | `router.py` | `APIRouter(prefix="/product-reviews", tags=["product-reviews"])`. 모든 라우트에 `response_model`, `status_code`, `summary` |

필요 없는 파일은 지워도 된다 (예: 다른 도메인을 쓰지 않으면 `dependencies.py` 가 단순해진다). 파일 이름은 바꾸지 않는다.

다른 도메인이 필요할 때는 [레이어와 의존 방향](layers.md)의 표를 따른다 — 동작은 그 도메인 service 로,
목록에 붙일 값은 내 repository 의 조인으로, 응답에는 필요한 필드만 가진 내 스키마로.

## 4. 라우터 등록 — `api.py`

```python
from app.product_reviews.router import router as product_reviews_router

api_router.include_router(product_reviews_router)
```

`make run` 으로 띄우고 <http://localhost:8000/docs> 에서 직접 호출해 본다.

## 5. 테스트

`tests/*/products/` 를 복사해서 고친다. 자세한 방법은 [테스트 작성](testing.md).

| 파일 | 내용 |
|---|---|
| `tests/factories/product_reviews.py` | `create_product_review()`(DB 저장), 단위 테스트용 객체 |
| `tests/unit/product_reviews/test_service.py` | 규칙과 예외. repository 는 mock |
| `tests/integration/product_reviews/test_repository.py` | 쿼리, 조인, DB 제약 |
| `tests/integration/product_reviews/test_router.py` | API 응답 전체 |

## 6. 확인

```bash
make check
```

lint(import 방향 포함), 타입, 테스트(도메인 경계 포함, 커버리지 80%), 취약점 검사를 모두 통과해야 한다.

## 체크리스트

- [ ] 도메인 폴더·모델 파일·enum 파일 이름이 같다 (복수형 snake_case)
- [ ] 모델에 `Meta.table` 이 있고, 모든 필드에 `description` 이 있다
- [ ] `db/models/__init__.py` 에 모델을 추가했다
- [ ] 마이그레이션을 만들고 SQL 을 읽어 봤다
- [ ] 요청 스키마는 `RequestSchema`, 응답 스키마는 `Schema` 를 상속한다. 모델을 응답으로 바로 내보내지 않는다
- [ ] 쿼리는 repository 에만 있다. 다른 도메인은 service 로만 쓴다
- [ ] 예외는 도메인 `exceptions.py` 에 `code`·`message` 와 함께 있다. `HTTPException` 을 쓰지 않는다
- [ ] `api.py` 에 라우터를 등록했다
- [ ] 테스트 세 종류를 썼다
- [ ] `make check` 가 통과한다
- [ ] PR 체크리스트의 마이그레이션 항목을 채웠다 (실행할 사람과 순서)
