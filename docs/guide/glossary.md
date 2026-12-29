# 용어집

문서와 코드 리뷰에서 자주 나오는 용어를 모았다. 각 용어는 **뜻 → 이 프로젝트에서는** 순서로 설명한다.
처음부터 읽을 필요는 없다. 다른 문서에서 링크를 따라왔다면 그 용어만 읽으면 된다.

목차: [구조](#구조) · [데이터베이스](#데이터베이스) · [API](#api) · [시간](#시간) · [테스트](#테스트) · [보안](#보안) · [도구와 협업](#도구와-협업) · [표기법](#표기법)

---

## 구조

<a id="domain"></a>
### 도메인 (domain)

서비스가 다루는 업무 영역 하나. 주문, 회원, 쿠폰, 검진 결과가 각각 도메인이다.

**이 프로젝트에서는** 도메인 하나가 `src/app/` 아래 폴더 하나다 (`orders/`, `coupons/`).
폴더 안의 파일 구성은 모든 도메인이 같다 (`router.py`, `service.py`, `repository.py` …).

<a id="layer"></a>
### 레이어 (layer)

코드를 **하는 일의 종류**에 따라 나눈 층. 위층은 아래층을 부를 수 있지만, 아래층은 위층을 모른다.

**이 프로젝트에서는** 한 도메인을 세 레이어로 나눈다.

| 레이어 | 비유 | 하는 일 |
|---|---|---|
| router | 접수 창구 | HTTP 요청을 받아 service 에 넘기고, 결과를 응답 모양으로 감싼다 |
| service | 담당 직원 | "취소는 결제 후 7일 이내만" 같은 업무 규칙을 판단한다 |
| repository | 문서 보관실 | DB 에서 꺼내 오고 넣는다. 판단은 하지 않는다 |

나누는 이유: 규칙을 바꿀 때는 service 만, 쿼리를 바꿀 때는 repository 만 보면 된다.
service 는 DB 없이 repository 를 가짜([mock](#mock))로 바꿔 테스트할 수 있다.

<a id="cohesion-coupling"></a>
### 응집도와 결합도 (cohesion, coupling)

- **응집도** — 함께 바뀌는 코드가 한곳에 모여 있는 정도. 높을수록 좋다.
  "주문 취소 규칙을 바꾸려면 몇 파일을 열어야 하나?" 가 적을수록 응집도가 높다.
- **결합도** — 한 곳을 고쳤을 때 다른 곳이 영향을 받는 정도. 낮을수록 좋다.
  "회원 코드를 고쳤더니 주문이 깨졌다" 가 일어나면 결합도가 높은 것이다.

둘은 자주 부딪힌다. 이 프로젝트는 부딪히면 **결합도를 낮추는 쪽**을 고른다.
응집도가 낮으면 "번거로운" 정도로 끝나지만, 결합도가 높으면 "예상 못 한 곳이 깨진다".
자세한 사례는 [ADR 0008](../decisions/0008-모듈-경계와-의존-방향.md).

<a id="dependency-direction"></a>
### 의존 방향 (import 방향)

A 가 B 를 import 하면 "A 가 B 에 의존한다". B 가 바뀌면 A 가 영향을 받는다.

**이 프로젝트에서는** 바깥(도메인) → 안쪽(`core`, `db.models`, `enums`, `lib`) 방향으로만 import 한다.
안쪽은 잘 바뀌지 않으니 많은 곳이 의존해도 안전하다. CI 에서 [import-linter](#import-linter) 가 검사한다.

<a id="circular-import"></a>
### 순환 import

A 가 B 를 import 하고 B 가 다시 A 를 import 하는 상태. Python 은 이걸 서버가 **시작될 때** 에러로 알려 주고,
원인을 찾기 어렵다. import 방향을 한쪽으로만 정해 두면 구조적으로 생기지 않는다.

<a id="di"></a>
### 의존성 주입 (Dependency Injection, DI)

함수나 클래스가 필요한 객체를 **스스로 만들지 않고 밖에서 받는 것**.

```python
# 스스로 만든다 — 테스트할 때 진짜 DB 를 쓰는 repository 를 바꿔 끼울 수 없다
class ItemService:
    def __init__(self) -> None:
        self.repository = ItemRepository()

# 밖에서 받는다 — 테스트에서 가짜 repository 를 넣을 수 있다
class ItemService:
    def __init__(self, repository: ItemRepository) -> None:
        self.repository = repository
```

**이 프로젝트에서는** FastAPI 의 `Depends` 로 주입한다. 각 도메인의 `dependencies.py` 에 "무엇을 어떻게 만들지"를 적고,
router 는 `Annotated[ItemService, Depends(get_item_service)]` 로 받는다.

---

## 데이터베이스

<a id="orm"></a>
### ORM, 모델

**ORM** 은 DB 테이블을 Python 클래스로 다루게 해 주는 라이브러리다. SQL 을 직접 쓰지 않고
`Item.filter(price__gte=1000)` 처럼 쓴다. 테이블 하나에 대응하는 클래스를 **모델**이라 부른다.

**이 프로젝트에서는** ORM 으로 Tortoise ORM 을 쓰고, 모델은 `src/app/db/models/<도메인>.py` 에 둔다.

<a id="schema"></a>
### 스키마 — 두 가지 뜻에 주의

같은 단어가 두 가지로 쓰인다.

| 말 | 뜻 | 이 프로젝트의 위치 |
|---|---|---|
| DB 스키마 | 테이블·컬럼 구조 | `db/models/` (모델로 표현) |
| API 스키마 | 요청·응답 JSON 의 모양 (Pydantic 클래스) | 각 도메인의 `schemas.py` |

이 프로젝트 문서에서 그냥 "스키마"라고 하면 **API 스키마**다. DB 쪽은 "모델" 또는 "테이블"이라고 쓴다.

<a id="active-record"></a>
### Active Record 와 Data Mapper

ORM 이 쿼리를 다루는 두 방식.

- **Active Record** — 모델 클래스가 직접 쿼리한다: `await Item.filter(...)`. Tortoise, Django ORM 이 이 방식이다.
- **Data Mapper** — 모델은 구조만 정의하고, 쿼리는 별도 객체가 한다: `session.execute(select(Item))`. SQLAlchemy 가 이 방식이다.

**이 프로젝트에서 중요한 이유**: Tortoise 는 모델을 import 하면 **어디서든 쿼리할 수 있다.**
"쿼리는 repository 에서만" 규칙을 도구로 막을 수 없어서 리뷰로 지킨다.

<a id="migration"></a>
### 마이그레이션

DB 구조 변경(테이블 추가, 컬럼 추가 등)을 **파일로 기록하고 순서대로 적용하는 것**.
모델을 고친 뒤 마이그레이션 파일을 생성하면, 모든 환경(로컬, 개발, 운영)에 같은 변경이 같은 순서로 적용된다.

**이 프로젝트에서는** `make makemigrations` 로 생성하고 `make migrate` 로 적용한다.
생성된 파일은 손으로 고치지 않는다.

<a id="transaction"></a>
### 트랜잭션

여러 DB 작업을 **전부 성공하거나 전부 취소되게** 묶는 것. 예: "주문 생성 + 쿠폰 사용 처리" 중
쿠폰 처리가 실패하면 주문 생성도 없던 일이 되어야 한다.

**이 프로젝트에서는** service 에서 `async with in_transaction(DEFAULT_CONNECTION):` 으로 연다. repository 는 열지 않는다.
연결 이름을 주는 것은 메시지허브 DB 연결이 함께 있기 때문이다.

<a id="fk-join"></a>
### FK, 조인

- **FK (Foreign Key, 외래 키)** — 다른 테이블의 행을 가리키는 컬럼. `orders.user_id` 는 `users.id` 를 가리킨다.
- **조인** — FK 로 연결된 두 테이블을 한 번의 쿼리로 함께 읽는 것.

<a id="n-plus-1"></a>
### N+1 조회

목록을 1번 조회한 뒤, 각 항목마다 관련 데이터를 1번씩 더 조회하는 문제. 주문 20건을 가져온 뒤
주문마다 회원을 따로 조회하면 쿼리가 1 + 20 = 21번 나간다. 목록이 길수록 느려진다.

```python
# ❌ 주문마다 회원 조회 — 쿼리 21번
orders = await Order.all().limit(20)
for order in orders:
    user = await User.get(id=order.user_id)

# ✅ 조인으로 한 번에 — 쿼리 1번
orders = await Order.all().select_related("user").limit(20)
```

**이 프로젝트에서는** 이 문제 때문에 다른 도메인 테이블의 **읽기·조인은 허용**한다 ([ADR 0008](../decisions/0008-모듈-경계와-의존-방향.md)).

<a id="soft-delete"></a>
### soft delete

행을 실제로 지우지 않고 `deleted_at` 같은 표시만 남기는 삭제 방식. 조회할 때마다
"삭제 표시가 없는 것만" 조건을 붙여야 한다. 이 조건을 빠뜨리면 지운 데이터가 화면에 나온다.

<a id="table-owner"></a>
### 테이블 소유 도메인

테이블마다 "이 테이블에 쓰기(생성·수정·삭제)를 책임지는 도메인"을 하나로 정한 것.
`coupons` 테이블은 `coupons` 도메인만 쓴다. 다른 도메인이 쿠폰을 사용 처리해야 하면 `coupons` 의 service 를 부른다.

---

## API

<a id="envelope"></a>
### 응답 envelope

실제 데이터를 공통 바깥 틀로 한 번 감싼 응답 모양. 편지(데이터)를 봉투(envelope)에 넣어 보내는 것과 같다.

```json
{"version": "…", "meta": {"requestId": "…"}, "success": true, "data": { 실제 데이터 }, "error": null}
```

클라이언트는 성공이든 실패든 같은 틀로 파싱할 수 있다.
**이 프로젝트에서는** 공통 `ApiResponse` 모양을 쓴다. 모든 API 가 같은 모양이라 웹이 같은 코드로 응답을 처리한다.

<a id="status-code"></a>
### HTTP 상태 코드

응답의 결과를 숫자로 알려 주는 값. 이 프로젝트에서 쓰는 것:

| 코드 | 뜻 | 예 |
|---|---|---|
| 200 | 성공 | 조회, 수정 |
| 201 | 생성됨 | 상품 등록 |
| 204 | 성공, 돌려줄 본문 없음 | 삭제 |
| 400 | 요청이 잘못됨 | 필수 값 누락, 형식 오류 |
| 401 | 로그인 필요 | 토큰 없음 |
| 403 | 권한 없음 | 남의 주문 조회 |
| 404 | 없음 | 존재하지 않는 상품 |
| 409 | 충돌 | 이미 있는 이름으로 등록 |
| 422 | 규칙상 처리 불가 | 기간이 지난 쿠폰 사용 |
| 500 | 서버 오류 | 처리하지 못한 예외 |

<a id="swagger"></a>
### Swagger (OpenAPI)

FastAPI 가 코드에서 자동으로 만들어 주는 API 문서. 서버를 띄우고 `/docs` 로 들어가면 볼 수 있다.
프론트엔드 개발자는 이 문서를 보고 API 를 쓴다. 그래서 모든 라우트에 `summary`, 모든 필드에 `description` 을 단다.

<a id="pagination"></a>
### 페이지네이션

목록을 한 번에 다 주지 않고 나눠서 주는 것. `?page=2&size=20` 이면 21~40번째 항목을 준다.

<a id="request-id"></a>
### 요청 ID (request ID)

요청 하나에 붙이는 고유 번호. 그 요청 처리 중에 남긴 모든 로그에 같은 ID 가 붙어서,
"이 에러가 난 요청에서 무슨 일이 있었나"를 로그에서 한 번에 찾을 수 있다. 응답의 `meta.requestId` 로도 돌려준다.

---

## 시간

<a id="utc-kst"></a>
### UTC, KST

- **UTC** — 세계 표준시. 시간대 계산의 기준점.
- **KST** — 한국 표준시. UTC 보다 9시간 빠르다 (`UTC+09:00`).

**이 프로젝트에서는** DB 에는 UTC 로 저장하고, API 응답에서 KST 로 바꿔 보여 준다.
해외 검진센터가 생기면 현지 일정은 따로 다룬다 ([발생 시각과 현지 일정](#instant-vs-local)).

<a id="instant-vs-local"></a>
### 발생 시각과 현지 일정

시각처럼 보이는 값도 뜻이 두 가지다.

- **발생 시각** — "언제 일어났나". 결제한 순간, 가입한 순간. 서울에서 보든 뉴욕에서 보든 **같은 한 순간**이다.
  그래서 기준(UTC)으로 저장하고, 보여 줄 때만 원하는 시간대로 바꾼다.
- **현지 일정** — "그 장소의 시계로 몇 시인가". 싱가포르 검진센터 오전 10시 예약은 **싱가포르 시계의 10시**라는 약속이다.
  한국 시각(11시)으로 바꿔 보여 주면 틀린 정보가 되고, 출장 간 사람의 휴대폰 시간대로 바꿔도 틀린 정보가 된다.
  그래서 날짜·시각을 장소 기준 그대로 저장하고, 장소의 시간대를 함께 둔다.

구분하는 질문: **"이 값을 다른 나라에서 보면 숫자가 달라져야 하나?"** 그렇다면 발생 시각, 아니라면 현지 일정이다.

**이 프로젝트에서는** 지금 모든 장소가 한국에 있어 둘 다 UTC 로 저장하고 KST 로 보여 준다.
해외 검진센터가 생기면 현지 일정을 장소의 시간대(`Asia/Singapore` 같은 IANA 이름) 기준으로 다루는 방식을 검토한다.

<a id="aware-naive"></a>
### aware / naive datetime

- **aware** — 시간대 정보가 붙어 있는 시각. `2026-10-27 15:00+09:00` 은 정확히 한 순간을 가리킨다.
- **naive** — 시간대 정보가 없는 시각. `2026-10-27 15:00` 은 한국 시각인지 UTC 인지 알 수 없다.

```python
datetime.now()      # ❌ naive — 서버 설정에 따라 값이 달라진다
datetime.now(UTC)   # ✅ aware UTC
```

<a id="iso-8601"></a>
### ISO 8601

날짜·시각을 문자열로 쓰는 국제 표준 형식. `2026-10-27T15:00:00+09:00` 에서 `T` 는 날짜와 시각의 구분,
`+09:00` 은 UTC 와의 차이(오프셋)다.

---

## 테스트

<a id="unit-integration"></a>
### 단위 테스트, 통합 테스트

- **단위 테스트 (unit)** — 함수나 클래스 하나를 떼어 내 확인한다. DB 없이 빠르게 돈다.
  이 프로젝트에서는 주로 service 의 업무 규칙을 확인한다.
- **통합 테스트 (integration)** — 여러 부분을 실제로 연결해 확인한다.
  이 프로젝트에서는 실제 MySQL 컨테이너를 띄우고 HTTP 로 API 를 호출해 응답 전체를 확인한다.

<a id="mock"></a>
### mock

테스트에서 진짜 객체 대신 넣는 가짜 객체. "이 메서드를 부르면 이 값을 돌려줘"라고 미리 정해 둘 수 있다.
service 를 테스트할 때 repository 를 mock 으로 바꾸면 DB 없이 규칙만 확인할 수 있다.

<a id="factory"></a>
### factory (테스트 데이터 생성 함수)

테스트에 필요한 데이터를 만들어 주는 함수. 필수 값은 알아서 채우고, 테스트에서 중요한 값만 바꿔 쓴다.

```python
item = await create_item(price=Decimal("0"))   # 이름 등 나머지는 factory 가 채운다
```

<a id="testcontainers"></a>
### testcontainers

테스트를 시작할 때 Docker 로 진짜 DB(MySQL)를 띄우고, 끝나면 지우는 라이브러리.
개발·운영 DB 를 건드리지 않고 실제 DB 와 같은 환경에서 테스트할 수 있다.

<a id="coverage"></a>
### 커버리지

테스트가 실행한 코드의 비율. 80% 면 코드 줄의 80% 가 테스트 중 한 번 이상 실행됐다는 뜻이다.
높다고 테스트가 좋은 건 아니지만, 낮으면 테스트가 확인하지 않는 코드가 많다는 신호다.

---

## 보안

<a id="samd"></a>
### 소프트웨어 의료기기 (SaMD), 디지털의료기기

하드웨어 없이 소프트웨어만으로 의료기기 기능(진단·치료 보조 등)을 하는 제품. 「디지털의료제품법」은 이를 포함해
디지털 기술을 쓰는 의료기기를 디지털의료기기로 묶어 관리한다.

**이 프로젝트에서는** 서버가 의료기기 기능을 맡으면 식약처 사이버보안 요구사항이 적용된다. 해당 여부는 인허가 담당과 정한다 ([보안 준수 기준](security-baseline.md)).

<a id="sbom"></a>
### SBOM (Software Bill of Materials)

소프트웨어에 들어간 라이브러리와 버전의 목록. 새 취약점이 공개됐을 때 "우리 제품에 들어 있나"를 바로 찾기 위해 만든다.

**이 프로젝트에서는** `uv.lock` 으로 만들 수 있다. 생성·보관은 아직 없다 ([보안 준수 기준](security-baseline.md) §4).

<a id="threat-modeling"></a>
### 위협 모델링

기능을 만들기 전에 "누가, 무엇을 노리고, 어떤 경로로 공격할 수 있나"를 적고 대책을 정하는 일. 허가 자료의 위험 관리 보고서에 들어간다.

<a id="audit-log"></a>
### 감사 로그 (audit log)

누가, 언제, 무엇을 조회·변경했는지 남기는 기록. 장애를 찾는 일반 로그와 달리 **책임 추적**이 목적이라,
행위자 ID 와 대상을 반드시 담고 함부로 지우거나 고칠 수 없게 보관한다.

---

## 도구와 협업

<a id="ci"></a>
### CI

PR 을 올리거나 main 에 머지할 때 자동으로 검사(린트, 타입 검사, 테스트)를 돌리는 것.
이 프로젝트는 GitHub Actions 를 쓰고, 설정은 `.github/workflows/ci.yml` 이다.

<a id="pre-commit"></a>
### pre-commit

`git commit` 할 때 자동으로 검사를 돌리는 도구. 포맷이 틀리거나 비밀 값이 들어 있으면 커밋 전에 막는다.
`make setup` 이 설치해 준다.

<a id="ruff-mypy"></a>
### Ruff, mypy

- **Ruff** — 코드 스타일·실수를 잡는 린터이자 포매터. `make fmt` 로 자동 수정, `make lint` 로 검사한다.
- **mypy** — 타입 힌트대로 코드가 맞게 쓰였는지 실행하지 않고 검사한다. `make typecheck`.

<a id="import-linter"></a>
### import-linter

"이 패키지는 저 패키지를 import 하면 안 된다" 같은 규칙을 검사하는 도구.
레이어 규칙과 [의존 방향](#dependency-direction)을 사람 대신 CI 가 확인한다.

<a id="adr"></a>
### ADR (Architecture Decision Record)

"왜 이렇게 만들었는지"를 결정마다 짧게 남기는 문서. 배경 → 고려한 대안 → 결정 → 결과(얻는 것, 잃는 것) 순서로 쓴다.
`docs/decisions/` 에 번호를 붙여 쌓는다. 규칙이 이상해 보이면 먼저 해당 ADR 을 읽고, 바꾸고 싶으면 새 ADR 을 쓴다.

<a id="codeowners"></a>
### CODEOWNERS

GitHub 에서 "이 경로가 바뀌면 이 사람이 리뷰해야 한다"를 정하는 파일.
이 프로젝트에서는 `db/models/` 와 `migrations/` 변경에 정해진 리뷰어가 붙는다.

<a id="team-contract"></a>
### 팀 계약 `[팀 계약]`

API 응답 모양처럼 서비스 밖에서 보이는 규칙. 규약 문서에 `[팀 계약]` 으로 표시한다.
웹이 이 규칙에 맞춰 만들어지므로, 바꾸면 웹도 함께 고친다. 바꿀 때는 ADR 을 쓴다.
이 서비스는 다른 서비스와 연동하지 않으므로 다른 서비스와 모양을 맞추지 않아도 된다.

<a id="dry-run"></a>
### dry-run

실제로 바꾸지 않고 "무엇이 바뀔지"만 보여 주는 실행. 데이터를 바꾸는 스크립트는 기본이 dry-run 이고,
`--apply` 를 줘야 실제로 쓴다.

<a id="blocking"></a>
### 블로킹 호출 (async 에서)

`async def` 함수 안에서 끝날 때까지 서버 전체를 멈춰 세우는 호출. `time.sleep()`, `requests.get()` 이 대표적이다.
이 동안 다른 요청을 하나도 처리하지 못한다. `await asyncio.sleep()`, `httpx.AsyncClient` 처럼 async 버전을 쓴다.

---

## 표기법

<a id="case-styles"></a>
### snake_case, PascalCase, kebab-case, UPPER_SNAKE_CASE, camelCase

| 표기 | 모양 | 이 프로젝트에서 쓰는 곳 |
|---|---|---|
| snake_case | `create_item` | 함수, 변수, 모듈, 파이썬 안의 스키마 필드 이름, DB |
| PascalCase | `ItemService` | 클래스 |
| UPPER_SNAKE_CASE | `MAX_PAGE_SIZE` | 상수, enum 값, 에러 코드 |
| kebab-case | `checkup-results` | URL 경로 |
| camelCase | `groupName` | 밖으로 나가고 들어오는 JSON 키, 쿼리·경로 파라미터 이름 (팀 계약, 규약 §4) |
