# 테스트 작성

도메인마다 테스트 세 종류를 쓴다. 각각 **무엇을 확인하는지**가 다르다. 규칙 목록은 규약 §13,
테스트 DB 의 배경은 [ADR 0018](../decisions/0018-테스트-DB-testcontainers.md).

## 세 종류

| 파일 | 대상 | 확인하는 것 | DB | 속도 |
|---|---|---|---|---|
| `tests/unit/<domain>/test_service.py` | service | 업무 규칙, 예외 변환 | 없음 (repository 는 mock) | 매우 빠름 |
| `tests/integration/<domain>/test_repository.py` | repository | 쿼리(정렬·필터·조인·페이지), DB 제약이 실제로 내는 예외 | MySQL | 빠름 |
| `tests/integration/<domain>/test_router.py` | API 전체 | 상태 코드, 응답 모양, `error.code` | MySQL | 빠름 |

왜 세 가지인가:

- service 단위 테스트는 "DB 가 이름 중복이면 `IntegrityError` 를 낸다"를 **가정**한다. 그 가정이 맞는지는
  repository 테스트가 실제 MySQL 로 확인한다.
- repository 테스트는 쿼리만 본다. 레이어를 모두 지난 결과(응답 모양, 상태 코드)는 API 테스트가 본다.
- 하나가 실패하면 원인이 어느 레이어인지 바로 보인다.

공통 코드(`core/`, `lib/`) 테스트는 `tests/unit/core/`, `tests/unit/lib/` 에 있다.
도메인 사이 import 규칙은 `tests/architecture/` 가 검사한다 (직접 쓸 일은 없다).

## 실행

```bash
uv run pytest tests/unit                          # DB 없이, 1초 안팎
uv run pytest tests/integration/products          # 한 도메인만
uv run pytest -k duplicate                        # 이름에 duplicate 가 들어간 테스트만
make test                                         # 전체 + 커버리지 80% 검사 (CI 와 같다)
```

통합 테스트는 Docker 가 켜져 있어야 한다. 처음 실행될 때 MySQL 9.7 컨테이너를 띄우고 **실제 마이그레이션 파일을
적용**한다. 개발·운영 DB 에는 절대 붙지 않는다. 테스트가 하나 끝날 때마다 모든 테이블을 비운다.
메시지허브(msg_hub)도 같은 테스트 DB 를 가리킨다. 우리 테이블이 아니라 마이그레이션이 없어 UMS_MSG 만
모델에서 바로 만든다. 실제 msg_hub 에는 붙지 않아 알림톡이 나가지 않는다.
알림톡 발송 작업은 테스트 앱에서 돌지 않는다. 실제 시계로 돌면 테스트가 넣은 예약을 건드리기 때문이다.
발송 규칙은 `EvaluationSendService` 와 `FollowUpSendService` 를 시각을 넘겨 직접 불러 확인한다.
월별 로그 테이블(UMS_LOG_YYYYMM)이 필요한 테스트는 `CREATE TABLE ... LIKE UMS_MSG` 로 만들고 끝나면 지운다.

## 이름

`test_<동작>_<조건>_<결과>` — 이름만 보고 무엇이 깨졌는지 알 수 있게 쓴다.

```
test_create_product_inactive_category_returns_422
test_find_products_paged_filters_combine
test_update_product_without_category_skips_category_check
```

본문은 준비 → 실행 → 확인 순서로, 빈 줄로 나눈다.

## 테스트 데이터 — `tests/factories/<domain>.py`

테스트 안에서 모델을 길게 만들지 않고 factory 함수를 쓴다. 필요한 값만 넘기고 나머지는 기본값을 쓴다.

```python
category = await create_product_category(is_active=False)   # DB 에 저장 (통합 테스트)
product = await create_product(category, status=ProductStatus.SOLD_OUT)
```

| 함수 | 쓰는 곳 | 만드는 것 |
|---|---|---|
| `create_<entity>()` | 통합 테스트 | DB 에 저장한 모델. 이름처럼 겹치면 안 되는 값은 자동으로 다르게 붙인다 |
| `build_<entity>()` | 단위 테스트 | 저장하지 않은 모델 (FK 가 없는 모델) |
| `build_<entity>_row()` | 단위 테스트 | FK 가 있는 모델 대신 쓰는 객체. Tortoise 모델은 DB 를 초기화해야 FK 를 붙일 수 있어 `SimpleNamespace` 로 대신한다 |

## service 단위 테스트

repository 를 `create_autospec` 으로 바꿔 끼운다. 실제 repository 에 없는 메서드를 부르거나 인자가 틀리면 실패한다.

```python
@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(ProductRepository, instance=True)
    return mock


async def test_create_product_inactive_category_raises_business_rule_error(
    service: ProductService, repository: AsyncMock, category_service: AsyncMock
) -> None:
    category_service.get_product_category.return_value = _category_response(is_active=False)

    with pytest.raises(ProductCategoryInactiveError):
        await service.create_product(_create_request())

    repository.create_product.assert_not_awaited()   # 규칙에 걸리면 저장하지 않는다
```

- 다른 도메인의 service 도 mock 으로 바꾼다. 그 도메인의 규칙은 그 도메인 테스트가 본다.
- "무엇을 저장했나"는 repository 에 넘긴 값(`assert_awaited_once_with`)으로 확인한다.

## repository 통합 테스트

`app` fixture 를 받으면 DB 가 준비된다. repository 를 직접 부른다.

```python
async def test_find_products_paged_joins_category_and_orders_newest_first(
    repository: ProductRepository,
) -> None:
    category = await create_product_category()
    older = await create_product(category)
    newer = await create_product(category)

    page = await repository.find_products_paged(PageQuery.model_validate({"page": 1, "size": 20}))

    assert [item.id for item in page.items] == [newer.id, older.id]
    for item in page.items:
        assert isinstance(item.category, ProductCategory)   # JOIN 으로 가져왔다 (N+1 아님)
```

DB 제약은 실제로 예외가 나는지 본다: 이름 중복 → `IntegrityError`, 상품이 있는 카테고리 삭제 → `IntegrityError`.

## API 통합 테스트

`client` fixture 로 HTTP 를 호출하고 응답 전체를 본다.

```python
async def test_create_product_inactive_category_returns_422(client: AsyncClient) -> None:
    category = await create_product_category(is_active=False)

    response = await client.post(_URL, json=_create_body(category.id))

    assert response.status_code == 422
    assert _error_code(response.json()) == "PRODUCT_CATEGORY_INACTIVE"
    assert not await Product.exists()   # 저장되지 않았다
```

- 성공은 `data` 의 값, 실패는 상태 코드와 `error.code` 를 본다. `message` 문구는 확인하지 않는다 — 문구를 다듬을 때 테스트가 깨진다.
- 시각은 `+09:00` 으로, 금액은 문자열로 나가는지 한 번은 확인한다.

## 테스트가 정말 버그를 잡는지

새 테스트를 쓰면, 확인하려는 코드를 잠깐 틀리게 바꿔서 테스트가 **실패하는지** 본다. 처음부터 통과만 하는 테스트는
아무것도 지키지 않을 수 있다. 확인한 뒤 코드를 되돌린다.
