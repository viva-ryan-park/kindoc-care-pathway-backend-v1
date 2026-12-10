# 코드 규약 (초안)

> 상태: **초안 — 검토 중**. 확정 전까지 바뀔 수 있다.

이 문서는 팀의 모든 FastAPI 프로젝트가 따르는 공통 구조와 개발 규칙이다.
새 프로젝트는 이 템플릿에서 시작하고, 이 문서를 그대로 따른다.
규칙마다 **이유**를 함께 적는다. 이유가 사라지면 규칙도 바꿀 수 있다.

## 0. 이 문서를 읽는 법

- 이 문서는 **작업하다 찾아보는 규칙 사전**이다. 구조를 처음 익힌다면 `docs/README.md` 의 읽는 순서를 먼저 본다.
  처음 보는 용어는 [용어집](guide/glossary.md)에 있다.
- 주요 규칙에는 ❌(하지 않는 코드)와 ✅(하는 코드) 예시를 붙였다.
- 규칙은 두 종류다.
  - **[팀 계약](guide/glossary.md#team-contract)** — API 응답 모양처럼 서비스 밖에서 보이는 규칙.
    팀의 앱·웹·어드민 클라이언트가 어느 서비스든 같은 방식으로 처리할 수 있도록 **모든 서비스가 똑같이** 지킨다.
    한 서비스에서만 바꾸지 않는다. 문서에서 `[팀 계약]` 으로 표시한다.
  - **내부 규칙** — 코드 안에서만 보인다. 서비스 사이 일관성을 위한 것으로, 바꿀 때는 ADR 로 팀 전체 규칙을 바꾼다.
- 가능한 규칙은 도구가 검사한다(§14). 도구가 못 잡는 규칙은 리뷰와 `.claude/rules/` 로 지킨다.
- 규칙을 바꾸려면 `docs/decisions/` 에 [ADR](guide/glossary.md#adr) 을 쓰고 이 문서를 같은 PR 에서 고친다.

## 1. 폴더 구조

### 1.1 저장소 루트

```
.
├── src/app/                  # 애플리케이션 코드 (§1.2)
├── tests/                    # unit/, integration/, factories/ (§13)
├── migrations/               # Tortoise 마이그레이션 — 생성물, 손으로 고치지 않는다
├── scripts/                  # 사람이 직접 실행하는 운영·데이터 스크립트
├── docker/
│   ├── Dockerfile            # 멀티스테이지: builder(uv) → runtime(python slim, non-root), gunicorn 실행
│   └── mysql/conf.d/my.cnf   # 로컬 MySQL: utf8mb4, time_zone +00:00
├── .github/
│   ├── workflows/ci.yml      # lint → typecheck → test → audit → docker build
│   ├── CODEOWNERS            # (GitHub 작업 흐름을 정할 때 추가) db/models/, migrations/ 리뷰어 지정
│   └── pull_request_template.md
├── docs/
│   ├── README.md             # 문서 지도 — 무엇을 언제 읽나
│   ├── guide/                # 처음 읽는 사람을 위한 설명, 용어집
│   ├── conventions.md        # 이 문서 — 규칙 사전
│   └── decisions/            # ADR — 결정의 이유
├── .claude/rules/            # Claude Code 용 규칙 (이 문서의 요약)
├── CLAUDE.md
├── docker-compose.yml        # 로컬 개발: db(make up), 운영과 같은 이미지의 app(make up-app)
├── Makefile                  # 모든 개발 명령의 입구
├── gunicorn.conf.py          # 컨테이너 실행 설정 (Uvicorn worker, 워커 수·타임아웃)
├── pyproject.toml  uv.lock  .python-version
├── .env.example
└── .pre-commit-config.yaml  .secrets.baseline  .editorconfig  .gitignore  .dockerignore
```

- `Dockerfile` 은 `docker/` 에 두고 빌드 컨텍스트는 루트로 한다: `docker build -f docker/Dockerfile .`
  `.dockerignore` 는 컨텍스트 루트에 있어야 적용되므로 루트에 둔다.
  이유: 컨테이너 관련 파일(이미지, DB 설정)을 한곳에 모으되, 이미지는 `src/`·`pyproject.toml` 을 함께 담아야 한다.
- `docker-compose.yml` 은 루트에 둔다. `docker compose` 가 별도 옵션 없이 찾는 위치다.
- 이미지는 root 가 아닌 사용자(`app`)로 실행한다. 앱 코드는 root 소유라 실행 중에 고칠 수 없다.
  컨테이너 안에 파일을 써야 하는 기능이 생기면 그 폴더만 `app` 사용자에게 열어 준다 (`/tmp` 는 쓸 수 있다).
- 이미지에는 `.dockerignore` 가 허용한 파일만 들어간다 (`.env`, 테스트, 문서는 들어가지 않는다).
- 마이그레이션은 사람이 실행한다(ADR 0003). 같은 이미지로 일회성 컨테이너를 띄운다:
  `docker run --rm -e DATABASE_URL=... <이미지> tortoise migrate`
- 배포(CD) 파일 — 이미지 레지스트리 push, 태스크 정의, 인프라 코드 — 은 배포 대상이 정해질 때
  `deploy/<환경>/` 과 `.github/workflows/cd.yml` 로 추가한다. 이번 템플릿 범위가 아니다.
- 명령은 `Makefile` 타깃으로 실행한다. CI 도 같은 타깃을 부른다.
  이유: 로컬과 CI 가 다른 명령을 돌리면 "로컬에선 통과했는데 CI 에서 실패"가 생긴다.
- `scripts/` 규칙:
  - 스크립트는 `app` 을 import 해도 되지만, `app` 은 `scripts` 를 import 하지 않는다.
  - 파일 첫머리 docstring 에 목적, 실행 방법, **DB 에 쓰는지 여부**를 적는다.
  - 데이터를 바꾸는 스크립트는 기본이 dry-run 이고 `--apply` 를 줘야 실제로 쓴다.
    이유: 운영 DB 에 실제 회원·검진 데이터가 있다. 잘못 실행해도 아무것도 바뀌지 않는 쪽이 기본이어야 한다.

### 1.2 `src/app`

```
src/app/
  main.py              # create_app(): 라우터·미들웨어·예외 핸들러 등록만
  api.py               # /api/v1 라우터 집계
  core/                # 도메인을 모르는 공통 코드
    config.py          # Settings
    logging.py         # loguru 설정 (출력 형식, 요청 ID, 표준 logging 통합)
    middleware.py      # 요청 ID, 액세스 로그
    exceptions.py      # ApiError 계층 + 예외 핸들러
    responses.py       # ApiResponse, PageData, PageResponse, ok()
    schemas.py         # Schema, RequestSchema 베이스
    pagination.py      # PageParams, paginate(), to_page_response()
    constants.py       # 앱 전체에서 쓰는 고정 값
  db/
    base.py            # 공통 컬럼 mixin (id, created_at, updated_at)
    config.py          # TORTOISE_ORM 설정
    models/            # 모든 Tortoise 모델 — 도메인당 파일 하나
      __init__.py      # 모든 모델 모듈을 모아 Tortoise 에 한 번에 등록
  enums/               # DB 에 저장되거나 여러 레이어가 쓰는 enum — 도메인당 파일 하나 (§1.4)
  lib/                 # 앱을 모르는 순수 함수 (§1.3)
  integrations/        # 외부 서비스 클라이언트 (§1.3)
  health/              # GET /health — 로드밸런서·컨테이너 헬스 체크. 운영용 API 라 router.py, schemas.py 만
  commands/            # 서버에서 사람이 직접 실행하는 관리 명령 (python -m app.commands.<이름>). API 로 열지 않는 일만
  <domain>/            # 도메인 하나 = 폴더 하나, 파일 세트 고정
    router.py
    schemas.py
    service.py
    repository.py
    exceptions.py
    dependencies.py
```

- 새 도메인은 `fastapi-template` 저장소의 예시 도메인을 복사해서 시작한다. 단순한 기준 정보는 `product_categories/`,
  다른 도메인을 참조·조인하면 `products/`. 이 저장소에는 예시 도메인이 없다.
- 도메인 폴더에는 위 6개 파일만 둔다. 필요 없는 파일은 만들지 않아도 된다. 이름은 바꾸지 않는다.
  이유: 도메인마다 `apis/`·`routes/`, `schema/`·`dtos/`, `repositories/`·`repository.py` 처럼 모양이 다르면
  "이 도메인의 쿼리는 어디 있나"를 매번 찾아야 한다. 파일 이름이 고정되면 어느 도메인이든, 어느 프로젝트든 같은 곳을 연다.
- 파일 하나가 400줄을 넘으면 파일을 쪼개지 말고 **하위 도메인으로 폴더를 나눈다**
  (예: `orders/` → `orders/`, `order_cancellations/`). 각 폴더는 다시 같은 파일 세트를 갖는다.
  이유: `services/a.py`, `services/b.py` 로 쪼개기 시작하면 구조가 다시 도메인마다 달라진다.
- 도메인 폴더 이름은 복수형 snake_case (`items`, `checkup_results`).
- `health/` 는 업무 도메인이 아니라 운영용 API(헬스 체크)다. 그래도 API 이므로 다른 도메인과 같이
  `router.py`·`schemas.py` 에 둔다. 업무 로직과 DB 접근이 없어 service·repository 는 만들지 않는다.
- 모델은 도메인 폴더가 아니라 `db/models/<domain>.py` 에 둔다.
  이유: 도메인 사이 FK·조인이 많고, DB 를 어드민·배치 같은 다른 저장소가 함께 읽는 경우가 많다. 스키마는 한 도메인의 내부 구현이 아니라
  공유 계약이라 한곳에 모은다. Tortoise 는 모델 모듈을 설정에 직접 나열해야 하는데, 한 패키지에 모이면
  등록 누락("model not found")도 사라진다. `db/models/` 와 마이그레이션은 CODEOWNERS 로 리뷰어를 지정한다.

### 1.3 공통 코드는 어디에 두나

`utils.py`, `helpers.py`, `common/`, `misc.py` 같은 이름은 쓰지 않는다. **무엇에 의존하는지**로 위치를 정한다.

| 코드 | 위치 | 예 | import 가능한 것 |
|---|---|---|---|
| 앱을 모르는 순수 함수 | `lib/<주제>.py` | `lib/masking.py`(전화번호 마스킹), `lib/timezones.py`(시간대 변환) | 표준 라이브러리, 서드파티만. `app.*` 금지 |
| 앱 전체의 공통 인프라 | `core/` | 응답, 예외, 페이지네이션, 로깅, 설정 | `lib` |
| 외부 서비스 연동 | `integrations/<서비스>/client.py` | `integrations/slack/client.py`, `integrations/fcm/client.py` | `core`, `lib` |
| 한 도메인에서만 쓰는 로직 | 그 도메인의 `service.py` 안 `_` 함수 | 가격 계산, 상태 전이 표 | — |

- 모듈 이름은 내용을 말해야 한다. `lib/utils.py` 가 아니라 `lib/masking.py`.
  이유: `common/`, `helper/`, `utils/` 같은 이름의 폴더는 무엇이든 들어갈 수 있어서, 시간이 지나면 여러 개가 생기고
  같은 기능이 여러 곳에 따로 만들어진다. 이름이 주제를 말하면 이미 있는지 찾을 수 있다.
- **처음에는 쓰는 도메인 안에 둔다. 두 번째 도메인이 필요해질 때 `lib/` 로 옮긴다.**
  이유: 한 곳에서만 쓰는 코드를 미리 공통으로 빼면, 공통 폴더가 한 도메인의 사정으로 채워진다.
- 외부 연동은 도메인 service 가 직접 HTTP 를 부르지 않고 `integrations/` 의 클라이언트를 주입받는다.
  이유: 테스트에서 클라이언트만 바꿔 끼울 수 있고, 인증·재시도·타임아웃이 한곳에 모인다.
- 표준 라이브러리 이름과 같은 모듈 이름(`lib/datetime.py`, `lib/json.py`)은 쓰지 않는다.

```
❌ common/utils.py          # 날짜 변환, 전화번호 마스킹, 슬랙 전송이 한 파일에
❌ orders/helpers.py        # 이름만 보고 무엇이 들어 있는지 알 수 없다
❌ lib/date_utils.py        # "utils" 는 주제가 아니다

✅ lib/timezones.py         # 시간대 변환·표시 (KST, to_kst, format_kst_date, kst_day_range)
✅ lib/masking.py           # 개인정보 마스킹
✅ integrations/slack/client.py
✅ orders/service.py 안의 _calculate_refund_amount()   # 주문에서만 쓰는 계산
```

### 1.4 enum 과 상수

**enum 위치**

| enum | 위치 |
|---|---|
| DB 에 저장되거나 모델·스키마·service 가 함께 쓰는 것 (주문 상태, 상품 유형) | `enums/<domain>.py` |
| 여러 도메인이 같은 뜻으로 쓰는 것 (성별, 플랫폼) | `enums/common.py` |
| API 쿼리 옵션으로만 쓰는 것 (정렬 기준, 날짜 조회 기준) | 그 도메인의 `schemas.py` |

- `enums/` 는 `app` 의 다른 패키지를 import 하지 않는다. `db.models`, 스키마, service 가 모두 import 하기 때문이다.
- **같은 뜻의 enum 은 한 번만 정의한다.**
  이유: 주문 상태 enum 이 여러 곳에 따로 정의되면 값을 하나 추가할 때 어느 것을 고쳐야 하는지 알 수 없고,
  고치지 않은 쪽은 새 값을 모른 채 동작한다.

**enum 작성법**

```python
# ❌ 정수 값, Enum 접미어 — DB 에 3 이 보이면 무슨 상태인지 코드를 찾아봐야 한다
class OrderStateEnum(IntEnum):
    PENDING = 1
    PAID = 2
    CANCELLED = 3


# ✅ enums/orders.py
class OrderStatus(StrEnum):
    PENDING = "PENDING"
    PAID = "PAID"
    CANCELLED = "CANCELLED"
```

- `StrEnum` 을 쓰고, 값은 멤버 이름과 같은 `UPPER_SNAKE_CASE` 문자열로 한다. DB 에는 `CharEnumField` 로 저장한다.
  이유: DB 를 직접 조회하거나 로그·API 응답을 볼 때 `3` 보다 `"PAID"` 가 뜻을 바로 알려 준다.
  정수 enum 은 중간에 값을 끼워 넣거나 순서를 바꿀 때 기존 데이터와 어긋나기 쉽다.
- 클래스 이름은 단수형 PascalCase, `Enum` 접미어를 붙이지 않는다 (`OrderStatus`, `OrderStatusEnum` ✗).
- 값 **추가**는 자유롭다. 값 **이름 변경·삭제**는 DB 데이터와 클라이언트가 모두 깨지므로 마이그레이션과
  클라이언트 배포 계획이 있어야 한다 (ADR 대상).
- 정수 값이 외부 규격(결제사 코드 등)으로 정해진 경우에만 `IntEnum` 을 쓰고, 그 이유를 docstring 에 적는다.

**상수 위치**

| 값 | 위치 |
|---|---|
| 환경마다 다른 값 (URL, 타임아웃, 기능 플래그) | `Settings` (§12) — 상수가 아니다 |
| 한 모듈에서만 쓰는 값 | 그 모듈 상단 |
| 한 도메인 전체에서 쓰는 값 | 그 도메인 `service.py` 상단 |
| 앱 전체에서 쓰는 값 (`MAX_PAGE_SIZE`) | `core/constants.py` |
| 앱을 모르는 값 (`KST = ZoneInfo("Asia/Seoul")`) | 관련 `lib/<주제>.py` |

## 2. 레이어

[레이어](guide/glossary.md#layer)는 코드를 하는 일에 따라 나눈 층이다. 호출 방향은 한쪽뿐이다.

```
router  →  service  →  repository  →  db.models
```

| 레이어 | 하는 일 | 하지 않는 일 |
|---|---|---|
| router | 요청 스키마 받기, service 호출, 응답 스키마로 감싸기 | 비즈니스 판단, ORM 접근, `try/except` |
| service | 비즈니스 규칙, 트랜잭션 경계, 도메인 예외 발생 | `HTTPException`·`Request` 사용, ORM 직접 호출 |
| repository | Tortoise 쿼리 | 비즈니스 판단, 예외로 "없음" 표현 |
| db.models | 테이블 정의 | 로직(계산 프로퍼티 외), 도메인 코드 import |

- 모델 쿼리는 repository 에서만 한다. service 가 `Item.filter()` 를 부르지 않는다.
  Tortoise 는 모델 자체가 쿼리 API 라서([Active Record](guide/glossary.md#active-record)) import 구조로는
  막을 수 없다 — 리뷰로 지킨다.
- **테이블마다 [소유 도메인](guide/glossary.md#table-owner)이 하나다.** 쓰기(생성·수정·삭제)는 소유 도메인의
  repository 에서만 한다. 다른 도메인 테이블은 목록 조회용 조인·읽기만 한다.
  이유: 쓰기는 상태 검사 같은 그 도메인의 규칙을 거쳐야 한다. 조인까지 막으면 [N+1 조회](guide/glossary.md#n-plus-1)가 생긴다.
- 다른 도메인의 **동작**(결제 취소, 쿠폰 사용 등)이 필요하면 그 도메인의 service 를 주입받는다.
  다른 도메인의 repository 는 import 하지 않는다.
- 다른 도메인의 schemas 는 그 도메인 service 가 돌려준 값의 타입 힌트로만 쓴다. 자기 요청·응답 스키마에
  품거나 상속하지 않고, 필요한 필드만 가진 자기 스키마를 만든다 (`OrderUserSummary`).
  이유: 스키마는 그 도메인 API 의 외부 계약이다. 품으면 다른 도메인 API 가 바뀔 때 내 API 응답도 말없이 바뀐다.
- 패키지별로 import 할 수 있는 것의 전체 표와 각 규칙의 이유는 ADR 0008 (`docs/decisions/0008-모듈-경계와-의존-방향.md`).
- ORM 모델은 응답으로 바로 내보내지 않는다. 항상 `XxxResponse` 로 바꾼다.
  이유: 컬럼을 추가했을 때 API 응답이 함께 바뀌는 사고를 막는다.
- 이 방향은 `import-linter` 와 아키텍처 테스트가 검사한다(§14).

**예시 1 — 업무 판단은 service 에서**

```python
# ❌ router 가 판단하고 DB 를 직접 만진다
@router.post("/{order_id}/cancellations")
async def cancel_order(order_id: int) -> ApiResponse[OrderResponse]:
    order = await Order.get(id=order_id)
    if order.status != OrderStatus.PAID:
        raise HTTPException(status_code=422, detail="취소할 수 없어요")
    order.status = OrderStatus.CANCELLED
    await order.save()
    return ok(order)


# ✅ router 는 넘기고 감싸기만 한다
@router.post(
    "/{order_id}/cancellations",
    response_model=ApiResponse[OrderResponse],
    status_code=status.HTTP_201_CREATED,
    summary="주문 취소",
)
async def cancel_order(
    order_id: int,
    service: Annotated[OrderService, Depends(get_order_service)],
) -> ApiResponse[OrderResponse]:
    return ok(await service.cancel_order(order_id))


# ✅ service 가 규칙을 판단하고, 쿼리는 repository 에 맡긴다
async def cancel_order(self, order_id: int) -> OrderResponse:
    order = await self.repository.get_order(order_id)
    if order is None:
        raise OrderNotFoundError()
    if order.status is not OrderStatus.PAID:
        raise OrderNotCancellableError()
    order = await self.repository.update_order(order, status=OrderStatus.CANCELLED)
    return OrderResponse.model_validate(order)
```

**예시 2 — 다른 도메인이 필요할 때**

```python
# ❌ 주문 service 가 쿠폰 repository 로 직접 쓴다
#    → 쿠폰 도메인의 "만료 확인", "사용 이력 기록" 규칙을 건너뛴다
from app.coupons.repository import CouponRepository

await self.coupon_repository.update_coupon(coupon, used=True)


# ✅ 쿠폰 도메인의 service 를 주입받아 부른다
class OrderService:
    def __init__(self, repository: OrderRepository, coupon_service: CouponService) -> None:
        self.repository = repository
        self.coupon_service = coupon_service

    async def create_order(self, request: OrderCreateRequest) -> OrderResponse:
        async with in_transaction():
            order = await self.repository.create_order(...)
            await self.coupon_service.use_coupon(request.coupon_id, order_id=order.id)
        return OrderResponse.model_validate(order)
```

**예시 3 — 다른 도메인의 스키마를 응답에 넣고 싶을 때**

```python
# ❌ 회원 API 의 응답 스키마를 그대로 품는다
#    → 회원 API 에 필드가 추가되면 주문 API 응답도 말없이 바뀐다
class OrderResponse(Schema):
    id: int
    user: UserResponse


# ✅ 주문 화면에 필요한 필드만 가진 자기 스키마를 만든다
class OrderUserSummary(Schema):
    id: int = Field(description="회원 ID")
    name: str = Field(description="회원 이름")


class OrderResponse(Schema):
    id: int = Field(description="주문 ID")
    user: OrderUserSummary = Field(description="주문한 회원")
```

## 3. API 설계

- 경로: `/api/v1/<리소스>`. 리소스는 **복수형 명사, kebab-case** (`/api/v1/checkup-results`).
  동작은 HTTP 메서드로 표현한다. `/getCoupon`, `/items/create` 같은 동작형 경로는 쓰지 않는다.
- 하위 리소스는 한 단계까지만 중첩한다: `/api/v1/orders/{order_id}/items`.
- 생성·조회·수정·삭제로 표현되지 않는 동작(취소, 승인, 재발송)은 **그 동작의 결과를 리소스로** 보고 `POST` 한다:
  주문 취소 → `POST /api/v1/orders/{order_id}/cancellations`.
  이유: 동사를 경로에 넣기 시작하면 `/cancel`, `/doCancel`, `/cancelOrder` 처럼 사람마다 다르게 짓는다.
- 경로·쿼리 파라미터 이름은 snake_case (`?page=1&size=20&sort_by=created_at`).

```
❌ POST /api/v1/getCoupon            동사 + camelCase
❌ POST /api/v1/items/create         동작을 경로에
❌ GET  /api/v1/checkupResult/3      단수형 + camelCase
❌ GET  /api/v1/users/1/orders/5/items/2   두 단계 넘게 중첩
❌ POST /api/v1/orders/{order_id}/cancel   동사

✅ GET    /api/v1/coupons/{coupon_id}
✅ POST   /api/v1/items
✅ GET    /api/v1/checkup-results/{checkup_result_id}
✅ GET    /api/v1/orders/{order_id}/items
✅ POST   /api/v1/orders/{order_id}/cancellations
```

| 동작 | 메서드 | 성공 상태 |
|---|---|---|
| 목록 | `GET /items` | 200 |
| 단건 | `GET /items/{item_id}` | 200 |
| 생성 | `POST /items` | 201 |
| 부분 수정 | `PATCH /items/{item_id}` | 200 |
| 삭제 | `DELETE /items/{item_id}` | 204 (본문 없음) |

- `PUT` 은 리소스를 통째로 바꾸는 경우에만 쓴다. 일반적인 수정은 `PATCH`.
- `PATCH` 는 값이 있는 필드만 바꾼다. 보내지 않거나 `null` 인 필드는 그대로 둔다
  (service 에서 `request.model_dump(exclude_none=True)`). 값을 비워야 하는 필드가 생기면 그 API 에서 따로 정한다.
- 모든 라우트에 `response_model`, `status_code`, `summary` 를 명시한다. `tags` 는 라우터 단위로 지정한다.
  이유: Swagger 가 프론트와의 계약서다. 빠진 라우트는 문서에서 응답 모양을 알 수 없다.

## 4. 응답 형식 `[팀 계약]`

모든 성공·실패 응답은 팀 공통 `ApiResponse` 모양이다
(실제 데이터를 공통 틀로 감싼 [envelope](guide/glossary.md#envelope)).

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "c0a8…"},
  "success": true,
  "data": {"id": 1, "name": "…", "created_at": "2026-10-27T15:00:00+09:00"},
  "error": null
}
```

- envelope 키(`requestId`)만 camelCase, **`data` 안은 snake_case** 다.
  이유: 팀의 앱·웹·어드민이 모든 서비스의 응답을 이 모양 하나로 파싱한다. 서비스마다 모양이 다르면
  클라이언트가 서비스별 처리 코드를 따로 가져야 한다.
- `version` 은 `<서비스 이름>Api/<메이저 버전>` 이다. 서비스마다 `Settings.api_version` 으로 정한다.
- router 는 `ApiResponse[ItemResponse]` 를 `response_model` 로 쓰고 `ok(data)` 헬퍼로 감싼다.
  `meta.requestId` 는 헬퍼가 채운다 — 라우터가 직접 넣지 않는다.
- 목록 응답의 `data` `[팀 계약]`:

  ```json
  {"items": [...], "page_data": {"page": 1, "pages": 5, "size": 20, "total": 93}}
  ```

  이유: 목록 화면의 페이지 처리를 클라이언트가 한 가지 코드로 하기 위해서다.
- 페이지 파라미터는 `?page=1&size=20`, size 최대 100. `core/pagination.py` 를 쓴다:
  router 는 `Annotated[PageParams, Depends()]` 로 받고, repository 는 `paginate(queryset, params)`,
  service 는 `to_page_response(page, XxxResponse)` 로 응답을 만든다.

## 5. 에러

### 5.1 응답 `[팀 계약]`

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "c0a8…"},
  "success": false,
  "data": null,
  "error": {
    "code": "ITEM_NOT_FOUND",
    "message": "상품을 찾을 수 없어요.",
    "details": null
  }
}
```

- `error.code` 는 에러를 구분하는 문자열 코드다 (`UPPER_SNAKE_CASE`).
  이유: 클라이언트가 `message` 문구로 분기하면 문구를 다듬을 때마다 앱이 깨진다. 숫자 코드(`"4000181"`)는
  뜻을 알려면 별도 표를 찾아야 한다. 뜻이 드러나는 문자열 코드로 분기하게 한다.
- `message` 는 **최종 사용자에게 그대로 보여 줄 수 있는 한국어 문장**으로 쓴다. 내부 정보(쿼리, 스택, ID 규칙)를 넣지 않는다.
- `details` 는 필드 단위 검증 오류 같은 구조화된 정보만 담는다.
- 에러를 추적할 때는 `meta.requestId` 를 쓴다. 서버 로그의 모든 줄에 같은 값이 `request_id` 로 남는다.
  외부 에러 추적 서비스(Sentry 등)는 쓰지 않는다. 이유: 외부로 데이터를 보내는 경로와 SOUP 가 늘고,
  로그를 `requestId` 로 찾는 것으로 충분하다.

### 5.2 예외 계층

`core/exceptions.py` 의 계층 하나만 쓴다.

| 클래스 | 상태 | 기본 `code` | 쓰는 경우 |
|---|---|---|---|
| `ApiError` | — | — | 모든 앱 예외의 부모. 직접 raise 하지 않는다 |
| `RequestError` | 4xx | — | 클라이언트 요청 오류의 부모. 직접 raise 하지 않는다 |
| `BadRequestError` | 400 | `BAD_REQUEST` | 형식은 맞지만 잘못된 입력 |
| `UnauthorizedError` | 401 | `UNAUTHORIZED` | 인증 안 됨 |
| `ForbiddenError` | 403 | `FORBIDDEN` | 권한 없음 |
| `NotFoundError` | 404 | `NOT_FOUND` | 리소스 없음 |
| `MethodNotAllowedError` | 405 | `METHOD_NOT_ALLOWED` | 지원하지 않는 메서드 (핸들러가 자동 변환) |
| `ConflictError` | 409 | `CONFLICT` | 중복, 동시 수정 충돌 |
| `BusinessRuleError` | 422 | `BUSINESS_RULE_VIOLATED` | 입력은 올바르지만 규칙상 처리할 수 없음 (기간 만료, 상태 전이 불가 등) |
| `ServerError` | 5xx | — | 서버 오류의 부모. 직접 raise 하지 않는다 |
| `InternalServerError` | 500 | `INTERNAL_SERVER_ERROR` | 처리할 수 없는 서버 오류 |
| `BadGatewayError` | 502 | `BAD_GATEWAY` | 외부 연동이 잘못된 응답을 줌 |
| `GatewayTimeoutError` | 504 | `GATEWAY_TIMEOUT` | 외부 연동 시간 초과 |

- 팀이 쓰던 계층(`ApiError` → `RequestError`/`ServerError`)을 그대로 쓰고, `code` 속성과 `ConflictError` 를 더했다.
  422 는 Pydantic 의 `ValidationError` 와 헷갈리지 않도록 `BusinessRuleError` 라고 부른다 (ADR 0005).

- 요청 검증 실패(`RequestValidationError`)는 **400**, `code: "VALIDATION_ERROR"`, `details` 에 필드 오류 `[팀 계약]`.
- 도메인 예외는 도메인의 `exceptions.py` 에서 위 클래스를 상속해 만들고, `code` 와 `message` 를 클래스 속성으로 고정한다.

  ```python
  class ItemNotFoundError(NotFoundError):
      code = "ITEM_NOT_FOUND"
      message = "상품을 찾을 수 없어요."
  ```

- 예외 이름은 `<대상><상황>Error`, 코드는 같은 뜻의 `UPPER_SNAKE_CASE`.
- 처리되지 않은 예외는 500 으로 바꾸고, ERROR 로그로 남기고, 응답에는 일반 문구만 보낸다.
- 라우터 미매칭 404, 405 도 같은 형식으로 바꾼다.
- 쓰지 않는 것: `HTTPException`(라우터 포함), 숫자 에러 코드, `errors.json` 같은 외부 코드 표.
  이유: 예외 계층이 여러 개 섞이면 같은 상황("없음")이 엔드포인트마다 다른 상태 코드와 다른 응답 모양으로 나간다.
  계층이 하나면 예외 핸들러 한 곳이 모든 에러를 같은 모양으로 바꾼다.
- 에러 응답에 본문 말고 더할 것이 있는 도메인 예외만 그 도메인의 핸들러를 `main.py` 에서 따로 등록한다.
  본문은 `core/exceptions.py` 의 `api_error_response()` 로 만들어 모양을 같게 하고, 그 위에 더할 것만 더한다.
  지금은 로그인의 `RefreshSessionEndedError`(리프레시 토큰 쿠키 지우기, §15) 하나다.
  이유: 예외가 라우터를 빠져나가면 라우터의 `response` 는 버려지고, router 에서 `try/except` 하지 않기 때문이다.

### 5.3 레이어별 책임

- repository 의 `get_<entity>` 는 없으면 `None` 을 돌려준다. raise 하지 않는다.
  "없음"을 오류로 볼지는 service 가 정한다.
- service 가 DB 예외를 도메인 예외로 바꾼다: `IntegrityError` → `ConflictError` 하위 예외,
  `OperationalError` → 그대로 올려 500.

```python
# ❌ service 가 HTTP 를 안다 — service 를 배치 작업이나 다른 service 에서 부를 때도 HTTP 예외가 나온다
from fastapi import HTTPException

async def get_item(self, item_id: int) -> ItemResponse:
    item = await self.repository.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="not found")


# ❌ repository 가 "없음"을 오류로 정한다 — 없는 게 정상인 경우(중복 검사)에도 try/except 가 필요해진다
async def get_item(self, item_id: int) -> Item:
    return await Item.get(id=item_id)          # 없으면 DoesNotExist


# ✅ repository 는 None, service 가 도메인 예외, 응답 변환은 예외 핸들러가 한다
async def get_item(self, item_id: int) -> Item | None:          # repository
    return await Item.get_or_none(id=item_id)


async def get_item(self, item_id: int) -> ItemResponse:          # service
    item = await self.repository.get_item(item_id)
    if item is None:
        raise ItemNotFoundError()
    return ItemResponse.model_validate(item)


# ✅ DB 제약 위반을 도메인 예외로 바꾼다
async def create_item(self, request: ItemCreateRequest) -> ItemResponse:
    try:
        item = await self.repository.create_item(ItemCreateData(...))
    except IntegrityError as error:
        raise ItemNameDuplicatedError() from error
    return ItemResponse.model_validate(item)
```

## 6. 의존성 주입

[의존성 주입](guide/glossary.md#di)은 필요한 객체를 스스로 만들지 않고 밖에서 받는 것이다.
`Annotated` 를 쓰되 **타입 별칭은 만들지 않는다.** 주입 대상이 시그니처에 그대로 보이게 한다.

```python
# items/dependencies.py
def get_item_repository() -> ItemRepository:
    return ItemRepository()


def get_item_service(
    repository: Annotated[ItemRepository, Depends(get_item_repository)],
) -> ItemService:
    return ItemService(repository)


# items/router.py
@router.get("/{item_id}", response_model=ApiResponse[ItemResponse], summary="상품 단건 조회")
async def get_item(
    item_id: int,
    service: Annotated[ItemService, Depends(get_item_service)],
) -> ApiResponse[ItemResponse]:
    return ok(await service.get_item(item_id))
```

```python
# ❌ 별칭 — 시그니처만 봐서는 무엇이 어떻게 주입되는지 알 수 없다
ItemServiceDep = Annotated[ItemService, Depends(get_item_service)]
async def get_item(item_id: int, service: ItemServiceDep) -> ...

# ❌ 기본값 방식 — FastAPI 밖에서 함수를 부르면 service 자리에 Depends 객체가 들어간다
async def get_item(item_id: int, service: ItemService = Depends(get_item_service)) -> ...

# ❌ 함수 안에서 직접 생성 — 테스트에서 바꿔 끼울 수 없다
async def get_item(item_id: int) -> ...:
    service = ItemService(ItemRepository())
```

- 쓰지 않는 것: `ItemServiceDep = Annotated[...]` 같은 별칭, `service: ItemService = Depends(...)` 기본값 방식.
  이유: `Annotated` 는 FastAPI 공식 권장 방식이고 함수를 FastAPI 밖에서 호출할 때도 타입이 맞는다.
  별칭은 쓰지 않는다 — 디버깅할 때 별칭 정의를 따라가지 않고 시그니처만 보고 무엇이 주입되는지 알아야 한다 (ADR 0007).
- 팩토리 이름은 `get_<도메인>_service`, `get_<도메인>_repository`.

## 7. 네이밍

### 7.1 일반

| 대상 | 규칙 | 예 |
|---|---|---|
| 모듈·함수·변수 | snake_case | `create_item` |
| 클래스 | PascalCase | `ItemService` |
| 상수 | UPPER_SNAKE_CASE, 모듈 상단 | `MAX_PAGE_SIZE = 100` |
| 모듈 밖에서 쓰지 않는 것 | `_` 접두어 | `_to_response()` |
| bool | `is_`, `has_`, `can_` 접두어 | `is_active` |
| 시각(datetime) | `_at` 접미어 | `paid_at` |
| 날짜(date) | `_date` 접미어 | `birth_date` |
| 개수 | `_count` 접미어 | `retry_count` |

- 약어를 만들지 않는다 (`req`, `res`, `cnt`, `qs` 금지; `request`, `response`, `count`, `queryset`).
  예외: `id`, `url`, `api`, `db`.

```python
# ❌
def calc(req, flag):           # 무엇을 계산? flag 가 True 면?
    cnt = len(req.itms)
    dt = datetime.now()        # 날짜? 시각? 어느 시간대?
    d = 3                      # 3 이 무슨 뜻?

# ✅
REFUND_DEADLINE_DAYS = 3

def calculate_refund_amount(order: Order, is_partial: bool) -> Decimal:
    item_count = len(order.items)
    requested_at = datetime.now(UTC)
```
- 매직 넘버는 상수로 뺀다 (Ruff `PLR2004` 는 켜지 않는다 — 리뷰로 본다).

### 7.2 스키마

| 용도 | 이름 |
|---|---|
| 생성 요청 본문 | `ItemCreateRequest` |
| 수정 요청 본문 | `ItemUpdateRequest` |
| 목록 쿼리 파라미터 | `ItemListQuery` |
| 응답 | `ItemResponse` |
| 목록 응답 항목이 다를 때 | `ItemSummaryResponse` |
| service ↔ repository 전달용 | `ItemCreateData` (frozen dataclass) |

- `DTO`, `ReqDTO`, `ResDTO` 접미어는 쓰지 않는다.

### 7.3 메서드

repository:

| 이름 | 반환 |
|---|---|
| `get_<entity>(id)` | 모델 또는 `None` |
| `get_<entity>_by_<field>(value)` | 모델 또는 `None` |
| `find_<entities>(...)` | `list[모델]` |
| `find_<entities>_paged(params, ...)` | 페이지 |
| `exists_<entity>(...)` | `bool` |
| `count_<entities>(...)` | `int` |
| `create_<entity>(data)` / `update_<entity>(model, data)` / `delete_<entity>(model)` | 모델 / 모델 / `None` |

- 엔티티 이름 없는 `get`, `create` 는 쓰지 않는다.
  이유: `update_item(` 으로 검색하면 호출부를 바로 찾을 수 있어야 한다.

service:

| 이름 | 동작 |
|---|---|
| `get_<entity>(id)` | 없으면 `<Entity>NotFoundError` raise |
| `list_<entities>(query, params)` | 페이지 또는 목록 |
| `create_<entity>(request)` | 생성 후 응답 스키마 반환 |
| `update_<entity>(id, request)` | |
| `delete_<entity>(id)` | |

- 같은 `get_item` 이 repository 에서는 `None` 을, service 에서는 예외를 낸다. 레이어가 다르므로 의도된 차이다.
- router 함수 이름은 호출하는 service 메서드와 같게 짓는다.

## 8. 스키마 (Pydantic v2)

- 모든 스키마는 `core/schemas.py` 의 `Schema` 를 상속한다 (`from_attributes=True`).
  요청 스키마는 `RequestSchema` (`extra="forbid"`) 를 상속한다 — 오타 난 필드를 조용히 버리지 않는다.
- 모든 필드에 `Field(description=...)` 를 단다. Swagger 가 계약서다.
- 금액은 `Decimal`, 실수형(`float`) 금지. 응답 JSON 에서는 문자열로 나간다 (`"price": "150000"`).
  이유: JSON 숫자는 받는 쪽(JavaScript)에서 실수로 읽혀 큰 금액·소수 금액의 정밀도가 깨질 수 있다.
- `class Config`, `.dict()`, `@validator` 같은 v1 문법은 쓰지 않는다 (`model_config`, `.model_dump()`, `@field_validator`).

## 9. DB · 모델

- 모든 모델은 `db/base.py` 의 mixin 을 상속한다: `id` BigInt PK, `created_at`, `updated_at`.
  이유: 모든 테이블이 같은 PK 타입과 생성·수정 시각을 가지면 조인과 이력 추적이 일관된다.
- `class Meta: table = "<복수형_snake_case>"` 를 항상 명시한다 (`orders`, `checkup_results`).
  이유: Tortoise 기본값(클래스 이름 소문자)에 맡기면 클래스 이름을 바꿀 때 테이블 이름도 바뀐다.
- [마이그레이션](guide/glossary.md#migration)은 Tortoise 내장 CLI 로 만든다 (`make makemigrations`, `make migrate`).
  생성된 파일은 손으로 고치지 않는다. 데이터 변환이 필요하면 `RunPython`/`RunSQL` 마이그레이션을 따로 만든다.
- [트랜잭션](guide/glossary.md#transaction)은 service 에서 `in_transaction()` 으로 연다. repository 는 트랜잭션을 열지 않는다.
  이유: "주문 생성 + 쿠폰 사용"처럼 무엇을 한 묶음으로 할지는 업무 규칙이다. repository 는 그 묶음을 모른다.

### 9.1 시간

**저장은 UTC, 보여 줄 때는 KST.** service·repository 안에서 시각은 UTC [aware datetime](guide/glossary.md#aware-naive) 만 다룬다.

| 위치 | 규칙 |
|---|---|
| 컬럼 | 시각은 `DatetimeField` (MySQL `DATETIME(6)`). `TIMESTAMP` 는 쓰지 않는다 |
| DB 세션 | 연결마다 `time_zone = '+00:00'`. 로컬 MySQL 도 `--default-time-zone=+00:00` |
| Tortoise | `use_tz=True`, `timezone="UTC"` |
| 코드 | 현재 시각은 `datetime.now(UTC)` 만. 인자 없는 `datetime.now()`, `datetime.utcnow()` 금지 (Ruff `DTZ`) |
| 응답 | KST 로 바꿔 ISO 8601 + 오프셋으로 내보낸다: `2026-10-27T15:00:00+09:00` |
| 요청 | 오프셋이 있으면 그대로 UTC 로 변환, 없으면 KST 로 보고 UTC 로 변환 |
| 로그 | 애플리케이션 로그도 UTC + 오프셋으로 남긴다: `2026-10-27T06:00:00.123456+00:00` (`core/logging.py` 의 JSON 출력). 로컬 콘솔 출력은 개발용이라 개발자 컴퓨터 시간대로 보인다 |

- 이유: 저장 기준이 서버·컨테이너·DB 세션 설정에 따라 달라지면 같은 코드가 다른 값을 저장한다.
  기준을 UTC 하나로 고정하고, 변환은 API 경계(`core/schemas.py` 의 공통 datetime 타입) 한 곳에서만 한다.
- 응답에 오프셋을 붙이는 이유: 오프셋 없는 문자열은 받는 쪽이 어느 시간대로 해석할지 알 수 없다.
- 로그를 KST 로 바꾸지 않는 이유: DB 시각·감사 기록·로그가 한 기준이어야 같은 사건을 시간 변환 없이 맞춰 볼 수 있다.
  KST 로 봐야 하면 로그 조회 화면의 시간대 설정이나 감사 기록 조회 API(KST 응답)에서 바꿔 본다.
- 응답 시각은 **초 단위까지**만 쓴다 (`2026-10-27T15:00:00+09:00`). 마이크로초(`.123456`)는 내보내지 않는다.
  이유: JavaScript `Date` 의 표준 형식은 소수점 이하 3자리까지라, 6자리는 브라우저마다 해석이 다를 수 있다.
- 클라이언트(Next.js 등)에 알려 줄 것:
  - 시각 문자열은 `new Date(...)` 로 읽으면 정확한 순간이 된다. 화면에 표시할 때는 **항상 `timeZone: "Asia/Seoul"` 을 지정**한다
    (`toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })`). 지정하지 않으면 Next.js 서버 렌더링(서버 시간대, 보통 UTC)과
    브라우저(사용자 시간대)의 결과가 달라진다.
  - 날짜만 있는 값(`"2026-10-27"`)은 `new Date()` 로 바꾸지 않고 문자열 그대로 쓴다. `new Date("2026-10-27")` 은
    UTC 자정으로 해석되어, 한국보다 느린 시간대에서는 하루 전날로 보인다.
- KST 는 `lib/timezones.py` 의 `KST` 상수 하나만 쓴다. 코드 곳곳에서 `ZoneInfo("Asia/Seoul")` 을 새로 만들지 않는다.
- **날짜만 있는 값**(수검일, 생년월일, 예약일)은 `DateField` (`DATE`) 로 저장하고 시간대 변환을 하지 않는다.
  이유: 날짜를 자정 datetime 으로 저장하고 UTC 로 바꾸면 하루 전날로 보인다 (10/27 00:00 KST = 10/26 15:00 UTC).
- "오늘", "이번 달" 같은 조회는 **KST 경계를 UTC 범위로 바꿔** `__gte` / `__lt` 로 조회한다.
  `DATE(created_at)` 처럼 SQL 에서 자르지 않는다 — 날짜가 UTC 기준이 되고 인덱스도 타지 못한다.

```python
# ❌ 서버 시간대에 따라 값이 달라진다
created_at = datetime.now()
expires_at = datetime.utcnow() + timedelta(days=7)    # naive — UTC 인지 알 수 없다

# ❌ 날짜를 datetime 으로 — 10/27 이 UTC 로 바뀌면 10/26 15:00 이 된다
checkup_date = fields.DatetimeField()

# ❌ SQL 에서 날짜로 자르기 — UTC 기준 날짜가 되고, 인덱스도 못 쓴다
#    WHERE DATE(created_at) = '2026-10-27'


# ✅
created_at = datetime.now(UTC)
checkup_date = fields.DateField()

start, end = kst_day_range(date(2026, 10, 27))        # lib/timezones.py — KST 하루를 UTC 범위로
await Order.filter(created_at__gte=start, created_at__lt=end)
```

**향후 고려 — 해외 검진센터.** 지금은 모든 장소가 한국에 있어 KST 로 보여 주면 된다. 해외 센터가 생기면
검진 예약 일시 같은 [현지 일정](guide/glossary.md#instant-vs-local)은 KST 로 바꾸면 틀린 정보가 된다
(싱가포르 센터 10시가 11시로 보인다). 그때 "날짜 + 시각 + 장소의 IANA 시간대(`Asia/Singapore`)로 저장하고 변환 없이 보여 주는" 방식을
ADR 로 검토한다. 지금 날짜와 시각을 나눠 저장해 두면(`DateField` 수검일 등) 그때 바꿀 것이 줄어든다.

## 10. 비동기

- I/O 는 `async def` 와 async 드라이버로 한다.
- `async def` 안에서 `time.sleep`, `requests` 등 블로킹 호출 금지 (Ruff `ASYNC` 가 잡는다).
- 블로킹 라이브러리를 꼭 써야 하면 `run_in_threadpool` 로 감싼다.

## 11. 로깅

loguru 를 쓴다. 출력 형식과 요청 ID 는 `core/logging.py` 가 한곳에서 설정하므로, 코드에서는 `logger` 를 import 해서 쓰기만 한다 (ADR 0009).

```python
from loguru import logger

logger.info("item_created", item_id=item.id)
```

- 메시지는 **이벤트 이름**만 쓴다: snake_case, `<대상>_<과거분사>` (`item_created`, `payment_failed`). 값은 키워드 인자로 넘긴다.
  loguru 는 키워드 인자를 레코드의 `extra` 에 담고, 배포 환경의 JSON 출력은 이를 최상위 필드로 펼친다.
- f-string 으로 메시지를 만들지 않는다. 이유: 수집기에서 필드로 검색·집계할 수 없다.
- 메시지에 `{` `}` 를 쓰지 않는다. loguru 가 키워드 인자로 메시지를 `format` 하려다 실패한다.
- `request_id`, `path`, `method` 는 미들웨어가 자동으로 붙인다. 직접 넣지 않는다.
- `logger.add()`, `logger.remove()` 는 `core/logging.py` 에서만 부른다. 다른 곳에서 출력 설정을 바꾸지 않는다.
- 출력 형식은 `LOG_JSON` 설정으로 정한다: 배포 환경은 `true`(한 줄 JSON), 로컬은 `false`(사람이 읽는 색 출력).
- **개인정보·건강정보는 로그에 남기지 않는다** (이름, 연락처, 주민번호, 검진 결과, 문진 응답, 좌표 등).
  ID 만 남긴다. 이유: 로그는 접근 통제가 DB 보다 느슨하고 오래 보관된다.
- 레벨: 예상한 실패(검증 오류, 404)는 `info` 이하, 재시도·외부 연동 실패는 `warning`, 500 은 `error`(예외 핸들러가 남긴다).

```python
# ❌ 문장으로 남긴다 — "주문 123 의 로그"를 검색·집계할 수 없다
logger.info(f"주문 {order.id} 결제 완료, 금액 {amount}")

# ❌ 개인정보를 남긴다
logger.info("user_registered", name=user.name, phone=user.phone)

# ❌ 예외를 삼키고 문자열만 남긴다 — 스택이 사라진다
except PaymentError as error:
    logger.error(str(error))


# ✅ 이벤트 이름 + 필드, ID 만
logger.info("order_paid", order_id=order.id, amount=str(amount))
logger.info("user_registered", user_id=user.id)

# ✅ 예외는 스택과 함께 — loguru 는 opt(exception=True) 또는 logger.exception()
except PaymentError:
    logger.opt(exception=True).warning("payment_request_failed", order_id=order.id)
    raise
```

## 12. 설정

- 설정은 `core/config.py` 의 `Settings` 에서만 읽는다. 다른 곳에서 `os.environ` 을 읽지 않는다.
- 환경 변수 이름은 `UPPER_SNAKE_CASE`, `Settings` 필드는 같은 이름의 snake_case.
- 새 설정을 추가하면 `.env.example` 에 예시 값과 함께 추가한다. 실제 시크릿은 쓰지 않는다.

```python
# ❌ 아무 데서나 환경 변수를 읽는다 — 어떤 설정이 있는지 한곳에서 볼 수 없고, 오타는 실행 중에야 터진다
timeout = int(os.environ.get("SLACK_TIMEOUT", "5"))

# ✅ Settings 에 타입과 기본값을 선언하고, 주입받아 쓴다
class Settings(BaseSettings):
    slack_timeout_seconds: int = 5

def get_slack_client(settings: Annotated[Settings, Depends(get_settings)]) -> SlackClient:
    return SlackClient(timeout=settings.slack_timeout_seconds)
```

## 13. 테스트

- `tests/unit/<domain>/`, `tests/integration/<domain>/` 로 도메인 구조를 따라간다.
  예시는 `fastapi-template` 저장소의 `tests/*/product_categories/`.
- 테스트 이름: `test_<동작>_<조건>_<결과>` (`test_create_item_duplicate_name_returns_409`).
- 도메인마다 세 가지를 쓴다.

  | 파일 | 대상 | 확인하는 것 | DB |
  |---|---|---|---|
  | `unit/<domain>/test_service.py` | service | 업무 규칙, 예외 변환. repository 는 mock (`create_autospec`) | 없음 |
  | `integration/<domain>/test_repository.py` | repository | 쿼리(정렬·필터·조인·페이지), DB 제약이 실제로 내는 예외 | MySQL |
  | `integration/<domain>/test_router.py` | API 전체 | HTTP 로 호출해 상태 코드, envelope, `error.code` | MySQL |

  이유: service 테스트는 "DB 가 IntegrityError 를 낸다"를 가정만 한다. 그 가정과 쿼리는 repository
  테스트가 실제 DB 로 확인하고, 레이어를 모두 지난 결과는 API 테스트가 확인한다.
- integration 테스트는 끝날 때마다 모든 테이블을 비운다 (`tests/integration/conftest.py`).
- 공통 코드(`core/`, `lib/`) 테스트는 `tests/unit/core/`, `tests/unit/lib/` 에 둔다. 미들웨어·예외 처리처럼
  요청이 필요한 것은 `make_app` fixture 로 DB 없이 앱을 만들어 HTTP 로 호출한다.
- 테스트 DB 는 testcontainers MySQL. 개발·운영 DB 에 연결하는 테스트를 만들지 않는다.
- 테스트 데이터는 `tests/factories/<domain>.py` 의 함수로 만든다. 테스트 안에서 모델을 직접 길게 생성하지 않는다.
- **보안 기능(인증, 잠금, 2차 인증, 비밀번호, 권한, 감사 기록)은 API 테스트로 확인한다.** 막혀야 하는 경우(틀린 값,
  잠김, 만료, 재사용, 다른 계정)를 각각 쓰고, 확인하려는 코드를 잠깐 틀리게 바꿔 테스트가 실패하는지 본다(변이 검사).
  이유: 이 테스트가 시험 결과서의 근거가 된다 (SI-03, 보안 준수 기준 §5).
- 커버리지 80% 이상. `make test` 와 CI 만 검사한다 — 작업 중에는 `uv run pytest tests/unit/...` 처럼
  일부만 돌려도 커버리지 때문에 실패하지 않는다.

## 14. 도구로 강제하는 규칙

| 규칙 | 도구 | 시점 |
|---|---|---|
| 포맷, import 정렬, 네이밍(`N`), 보안(`S`), 비동기(`ASYNC`), 시간대 없는 datetime(`DTZ`) | Ruff | pre-commit, CI |
| 타입 힌트 필수, 타입 오류 | mypy strict | pre-commit, CI |
| 패키지 층 방향: `lib`·`enums` 는 다른 `app` 패키지를, `core`·`db.models`·`integrations` 는 도메인을 import 하지 않음, router 는 repository·모델을 직접 import 하지 않음 | import-linter (`pyproject.toml`) | `make lint`, CI |
| 도메인 사이: 다른 도메인은 dependencies·service 로만 쓰고, 다른 도메인의 repository·router 는 import 하지 않음 | 아키텍처 테스트 (`tests/architecture/`) | `make test`, CI |
| 시크릿 커밋 금지 | detect-secrets | pre-commit |
| 오탈자 | codespell | pre-commit |
| 커밋 메시지 말머리 (§14.2) | pre-commit `commit-message-prefix` 훅 | commit-msg |
| 의존성 취약점 | pip-audit | CI |
| 커버리지 80% | pytest-cov | CI |

- detect-secrets 는 `.secrets.baseline` 에 등록된 값(로컬 DB 비밀번호, 테스트용 가짜 값)은 통과시키고
  새로 들어온 값만 막는다. 일부러 넣는 가짜 값이면 기준 파일을 갱신해 함께 커밋한다:
  `uv run detect-secrets scan --baseline .secrets.baseline`
- pre-commit 훅은 `make setup` 이 설치한다. 전체 파일에 직접 돌리려면 `uv run pre-commit run --all-files`.

### 14.1 코드 서식 — 사람이 외우지 않고 도구가 맞춘다

들여쓰기, 줄 길이, 따옴표, import 순서 같은 서식은 리뷰에서 지적하지 않는다. 설정 파일에 정해 두고 도구가 맞춘다.
이유: 서식을 사람이 맞추면 사람마다 결과가 다르고, 리뷰가 서식 이야기로 채워진다.

**어디에 정해져 있나**

| 설정 | 정하는 것 | 적용 범위 |
|---|---|---|
| `.editorconfig` | 들여쓰기 크기, 줄바꿈(LF), UTF-8, 파일 끝 빈 줄, 줄 끝 공백 제거 | 모든 파일. 타이핑할 때의 기본값 |
| `pyproject.toml` `[tool.ruff]` | Python 서식 전체: 줄 길이 100, 따옴표, 줄바꿈 위치, import 정렬 | `.py` 파일. **Python 서식의 최종 기준** |
| `.pre-commit-config.yaml` | 커밋 직전 검사: Ruff, mypy, 오타, 시크릿, 줄 끝 공백, 파일 끝 빈 줄, YAML·TOML 문법. 커밋 메시지 말머리 | 커밋되는 파일 (`migrations/` 제외) |
| `.vscode/settings.json` | 저장할 때 Ruff 로 포맷, import 정리 | VS Code |

| 파일 | 들여쓰기 |
|---|---|
| Python | 4칸 |
| TOML, YAML, JSON | 2칸 (`uv add` 도 기존 들여쓰기를 따른다) |
| Makefile | 탭 (make 문법상 필수) |

Ruff 는 `.editorconfig` 를 읽지 않는다. 두 파일의 Python 값(4칸, 100자)을 같게 유지한다.

**Ruff 는 언제 도나** — Python 에는 컴파일 단계가 없어서, 빌드할 때 자동으로 돌지 않는다.

| 시점 | 실행 | 고치나 |
|---|---|---|
| 직접 | `make fmt` | 고친다 |
| 파일 저장 | IDE 설정 (아래) | 고친다 |
| 커밋 | pre-commit 훅 | 고치고 **커밋을 멈춘다.** 바뀐 파일을 확인하고 다시 `git add` → `git commit` |
| PR | CI 의 `make lint` | 검사만 한다. 어긋나면 CI 실패 |

고치는 건 내 컴퓨터에서(저장 → 커밋), 검사는 CI 에서 한다. CI 가 코드를 고쳐 커밋하지 않는 이유: 리뷰하지 않은 변경이 브랜치에 들어간다.

**IDE 설정** — IDE 자체 포매터는 Ruff 와 결과가 조금 달라(줄을 나누는 위치, import 순서) `make lint` 에서 걸릴 수 있다.
Python 파일의 포매터를 Ruff 로 지정한다.

- PyCharm: `Settings → Tools → Ruff` 에서 Ruff 를 켜고, 저장 시 포맷과 "Reformat Code 에 Ruff 사용"을 켠다
  (버전에 따라 Ruff 플러그인 설치가 필요하다). `.editorconfig` 는 기본으로 읽는다.
- VS Code: 저장소의 `.vscode/settings.json` 과 권장 확장(Ruff, EditorConfig)을 설치하면 된다.

### 14.2 커밋 메시지

제목은 `[말머리] 제목` 형식으로 쓴다. 말머리 뒤에 한 칸 띄운다. commit-msg 훅이 검사한다.

| 말머리 | 쓰는 경우 |
|---|---|
| `[새기능]` | 새 기능 추가 |
| `[버그수정]` | 잘못된 동작 수정 |
| `[기능개선]` | 동작은 같고 성능·구조·코드를 개선 (리팩터링 포함) |
| `[기타]` | 문서, 설정, 의존성, 빌드, 테스트만 바꾼 경우 |

```
✅ [버그수정] 상품 목록의 판매 상태 필터가 무시되던 문제
❌ fix: 상품 목록 필터          말머리 형식이 아님
❌ [FIX] 상품 목록 필터          정해진 말머리가 아님
❌ [버그수정]상품 목록 필터      말머리 뒤에 공백 없음
```

- 이유: 말머리로 커밋 기록을 종류별로 모아 볼 수 있어야 한다 ("이번 배포에 들어간 버그 수정만").
  기존 저장소는 `[FIX]`, `[fix]`, `feat/` 처럼 형식이 섞여 있어 모아 볼 수 없었다.
- git 이 만드는 Merge·Revert 메시지는 그대로 둔다.
- 말머리를 바꾸려면 `.pre-commit-config.yaml` 의 `commit-message-prefix` 정규식과 이 표를 함께 고친다.

## 15. 인증

방식과 이유는 ADR 0021, 지킬 기준은 [보안 준수 기준](guide/security-baseline.md) §2.

- **로그인이 필요한 API 는 `get_current_account` 의존성을 받는다.** 로그인 없이 여는 API(헬스 체크, 로그인·토큰 갱신)만 받지 않는다.
  이유: 인증을 빠뜨린 API 가 생기지 않게, "받지 않은 API 는 공개"로 리뷰에서 바로 보이게 한다 (IA-01).

```python
from app.auth_sessions.dependencies import get_current_account
from app.auth_sessions.schemas import CurrentAccount


@router.get("/checkups")
async def list_checkups(
    current_account: Annotated[CurrentAccount, Depends(get_current_account)],
    service: Annotated[CheckupService, Depends(get_checkup_service)],
) -> ApiResponse[...]:
    return ok(await service.list_checkups(current_account))
```

- router 는 `auth_sessions` 의 `dependencies`·`schemas` 만 import 할 수 있다. 다른 도메인 router 사이 규칙(§2)의 유일한 예외다.
  이유: 모든 API 가 같은 인증 진입점을 써야 하는데, 각 도메인이 따로 만들면 확인 방법이 갈라진다.
- `CurrentAccount` 의 계정 유형·소속 센터는 요청 때 DB 에서 읽은 값이다. 토큰 안의 값을 믿지 않는다.
  센터 범위 제한은 service 가 `current_account.center_id` 로 한다.
- 토큰·비밀번호·리프레시 토큰 쿠키 값은 로그와 응답에 남기지 않는다 (§11).
- 오류 코드: 토큰 없음·잘못됨·세션 끝남은 401 `UNAUTHENTICATED`(화면은 토큰을 갱신하고 다시 요청),
  갱신 실패는 401 `SESSION_EXPIRED`(다시 로그인), 로그인 실패는 401 `LOGIN_FAILED`, 중지된 계정은 403 `ACCOUNT_STOPPED`,
  오래 로그인하지 않아 막힌 계정은 403 `ACCOUNT_INACTIVE`(관리자가 차단을 풀어야 한다).
  이미 로그인된 곳이 있으면 409 `DUPLICATE_SESSION`(사용자가 확인하면 `end_previous_session=true` 로 다시 로그인),
  다른 곳의 새 로그인으로 세션이 끝났으면 갱신 때 401 `SESSION_REPLACED`(그 사실을 알리고 다시 로그인).
- 갱신·연장이 실패하면 응답이 리프레시 토큰 쿠키를 지운다 (`RefreshSessionEndedError`, §5.2).
  같은 쿠키로 동시에 갱신하다 진 요청만은 지우지 않는다(`SessionExpiredError`).
  이유: 화면 스크립트는 HttpOnly 쿠키를 지울 수 없어, 남겨 두면 새로고침할 때마다 같은 쿠키로 갱신해 같은 오류를 받는다.
  끝난 세션의 토큰을 브라우저에 남기지도 않는다. 동시 갱신에서 진 응답이 늦게 오면 먼저 받은 새 쿠키를 지우게 되므로 예외로 둔다.
  로그인 실패가 반복되어 잠겼으면 403 `LOGIN_LOCKED`(`details[0].locked_until` 에 풀리는 시각).
  2차 인증: 등록한 계정이 번호 없이 로그인하면 401 `TOTP_REQUIRED`(같은 아이디·비밀번호에 `totp_code` 를 붙여 다시 로그인),
  번호가 틀렸거나 이미 쓴 번호면 401 `TOTP_INVALID`, 등록하지 않은 관리자의 요청은 403 `TOTP_SETUP_REQUIRED`
  (화면은 2차 인증 등록으로 보낸다), 등록 확정의 번호가 틀리면 422 `TOTP_CONFIRM_FAILED`, 이미 등록했으면 409 `TOTP_ALREADY_REGISTERED`.
  비밀번호: 바꿔야 하는 계정의 요청은 403 `PASSWORD_CHANGE_REQUIRED`(화면은 비밀번호 변경으로 보낸다),
  변경에서 현재 비밀번호가 틀리면 422 `CURRENT_PASSWORD_MISMATCH`, 작성 규칙에 맞지 않으면 422 `PASSWORD_POLICY_VIOLATION`,
  최근 비밀번호면 422 `PASSWORD_REUSED`.
- 로그인 잠금은 계정이 아니라 입력한 아이디(이메일)로 센다. 이유: 있는 계정만 잠기면 잠금 응답으로
  계정이 있는지 알 수 있다 (LG-01). 횟수·시간은 `LOGIN_LOCK_*` 설정이다 (보안 준수 기준 §3).
- **계정을 쓸 수 있게 하는 단계가 남은 계정은 `get_current_account` 가 막는다.** 순서는 비밀번호 변경(초기화된 계정, PW-05)
  → 2차 인증 등록(관리자 필수, 병원 담당자 선택, LG-03)이다. 그 단계 전에도 써야 하는 API 만 다른 의존성을 받는다.

  | 의존성 | 받는 API | 통과시키는 계정 |
  |---|---|---|
  | `get_current_account_before_password_change` | 비밀번호 변경, 로그아웃 | 비밀번호를 바꿔야 하는 계정, 2차 인증 미등록 관리자 |
  | `get_current_account_before_totp_setup` | 2차 인증 등록 준비·확정 | 2차 인증 미등록 관리자 |
  | `get_current_account` | 그 밖의 모든 API | 남은 단계가 없는 계정 |

  이유: 초기화된 비밀번호나 2차 인증 없이 다른 기능을 쓰는 상태가 생기지 않게 한다. 비밀번호를 먼저 바꾸게 하는 것은
  관리자가 알려 준 임시 비밀번호로 2차 인증까지 등록하지 못하게 하기 위해서다.
- **비밀번호 변경은 현재 비밀번호를 확인한 뒤 하고, 바꾸면 지금 세션을 포함해 그 계정의 세션을 모두 끝낸다 (PW-04).**
  현재 비밀번호 실패는 로그인 실패와 같은 횟수로 센다 (LG-02). 최근 `PASSWORD_HISTORY_COUNT` 개(지금 비밀번호 포함)는
  다시 쓰지 못한다 (PW-03). 경로는 `/auth/password` 다. 이유: 잠금·세션 종료가 인증 도메인에 있어 계정 도메인(`/me`)에서
  부를 수 없다 (§2).
- 2차 인증 등록은 서버가 상태를 들고 있지 않는다. 등록 준비가 비밀값을 주고, 등록 확정이 비밀값과 번호를 함께 받아
  번호가 맞을 때만 암호화해 저장한다. 비밀값은 `lib/encryption.py` 로 암호화하고 응답·로그에 다시 내보내지 않는다 (LG-04).
- **미사용 계정 차단은 저장하지 않고 로그인할 때 계산한다 (AC-05).** 마지막 로그인, 계정을 만든 시각, 차단을 푼 시각
  (`inactivity_released_at`) 중 가장 늦은 것부터 `ACCOUNT_INACTIVE_DAYS` 일이 지나면 막는다. 이유: 매일 상태를 바꾸는
  작업이 필요 없고, 기간 설정을 바꾸면 바로 반영된다. 갱신·연장에서는 확인하지 않는다 — 세션은 로그인 뒤 몇 시간만 가고
  로그인 때 마지막 로그인 시각이 바뀌므로, 살아 있는 세션은 이 기간에 걸릴 수 없다 (SS-03).
- 로그인 확인 순서는 잠금 → 비밀번호 → 계정 중지 → 미사용 차단 → 2차 인증 번호 → 중복 로그인이다.
  중지·미사용 차단은 비밀번호가 맞을 때만 알리고 로그인 실패로 세지 않는다 (LG-01). 2차 인증 번호 실패는 로그인 실패와
  같은 횟수로 세고, 지난 실패는 비밀번호와 번호가 모두 맞았을 때만 지운다. 이유: 비밀번호만 맞아도 지우면 비밀번호를
  아는 사람이 번호를 끝없이 넣어 볼 수 있다 (LG-02).
- 2차 인증 번호는 쓴 시간 구간보다 뒤의 것만 받는다. 쓴 구간은 로그인이 끝날 때(중복 로그인 확인 뒤) 남긴다.
  이유: 엿본 번호를 다시 쓰지 못하게 하면서, 중복 로그인 확인 뒤 같은 번호로 다시 보낼 수 있게 한다.
- 갱신(`/auth/refresh`)은 세션이 끝나는 시각을 늘리지 않는다. 늘리는 것은 사용자가 연장 안내에서 확인할 때 부르는
  연장(`/auth/extend`)뿐이다. 이유: 화면이 열려 있기만 해도 로그인이 끝없이 이어지지 않게 한다 (SS-01).

## 16. 감사 기록

방식과 이유는 ADR 0022, 남길 사건은 [보안 준수 기준](guide/security-baseline.md) AU-01.

- **누가 무엇을 했는지 남겨야 하는 행동은 `AuditLogService.record()` 로 `audit_logs` 에 남긴다.** 사건은
  `enums/audit_logs.py` 의 `AuditEvent`, 이유는 `AuditReason` 에 추가한다. 애플리케이션 로그(§11)는 감사 기록이 아니다.
  이유: 애플리케이션 로그는 운영용이라 보관·조회를 보장하지 않는다. 심사와 사고 조사에 쓸 기록은 DB 에 남긴다 (UC-04).
- **성공한 행동은 그 행동과 같은 트랜잭션 안에서 남긴다.** 기록이 실패하면 행동도 되돌려진다.
  **거절·실패는 예외를 던지기 직전, 트랜잭션 밖에서 남긴다.** 트랜잭션 안에서 남기면 예외로 되돌려질 때 함께 사라진다.
- 기록 저장이 실패하면 요청도 실패한다(500). 기록 없이 끝난 행동이 생기지 않게 한다 (UC-05).
- 비밀번호·토큰·쿠키 값·2차 인증 번호를 넘기지 않는다. 계정은 번호로 남긴다 (AU-02).
  예외: 로그인 사건은 입력한 아이디(이메일)를 남긴다. 없는 아이디로 시도하면 남길 계정 번호가 없기 때문이다.
- 감사 기록은 추가만 한다. 고치거나 지우는 코드(repository 메서드, API)를 만들지 않는다 (AU-03).
  `tests/integration/audit_logs/test_repository.py` 가 repository 에 추가 메서드만 있는지 확인한다.

```python
await self.audit_service.record(
    AuditEntry(
        event=AuditEvent.ACCOUNT_CREATED,
        actor_account_id=current_account.account_id,  # 한 사람
        target_account_id=account.id,                 # 대상
    )
)
```
