# 코드 규약

이 문서는 이 저장소의 공통 구조와 개발 규칙이다.
규칙마다 **이유**를 함께 적는다. 이유가 사라지면 규칙도 바꿀 수 있다.

## 0. 이 문서를 읽는 법

- 이 문서는 **작업하다 찾아보는 규칙 사전**이다. 구조를 처음 익힌다면 `docs/README.md` 의 읽는 순서를 먼저 본다.
  처음 보는 용어는 [용어집](guide/glossary.md)에 있다.
- 주요 규칙에는 ❌(하지 않는 코드)와 ✅(하는 코드) 예시를 붙였다.
- 규칙은 두 종류다.
  - **[팀 계약](guide/glossary.md#team-contract)** — API 응답 모양처럼 서비스 밖에서 보이는 규칙.
    Pathway 웹이 이 규칙에 맞춰 만들어지므로, 바꾸면 웹도 함께 고친다. 문서에서 `[팀 계약]` 으로 표시한다.
    이 서비스는 다른 서비스와 연동하지 않으므로 다른 서비스와 모양을 맞추지 않아도 된다.
  - **내부 규칙** — 코드 안에서만 보인다. 바꿀 때는 ADR 을 쓴다.
- 가능한 규칙은 도구가 검사한다(§14). 도구가 못 잡는 규칙은 리뷰와 `.claude/rules/` 로 지킨다.
- 규칙을 바꾸려면 `docs/decisions/` 에 [ADR](guide/glossary.md#adr) 을 쓰고 이 문서를 같은 PR 에서 고친다.

## 1. 폴더 구조

### 1.1 저장소 루트

```
.
├── src/app/                  # 애플리케이션 코드 (§1.2)
├── tests/                    # unit/, integration/, factories/ (§13)
├── migrations/               # Tortoise 마이그레이션 — 생성물, 손으로 고치지 않는다
├── docker/
│   ├── Dockerfile            # 멀티스테이지: builder(uv) → runtime(python slim, non-root), gunicorn 실행
│   └── mysql/conf.d/my.cnf   # 로컬 MySQL: utf8mb4, time_zone +00:00
├── .github/
│   ├── workflows/ci.yml      # lint → typecheck → test → audit → docker build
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
- 배포(CD) 파일은 이 저장소에 없다. CI 는 이미지를 빌드만 하고 올리지 않는다.
- 명령은 `Makefile` 타깃으로 실행한다. CI 도 같은 타깃을 부른다.
  이유: 로컬과 CI 가 다른 명령을 돌리면 "로컬에선 통과했는데 CI 에서 실패"가 생긴다.
- 서버에서 사람이 직접 실행하는 운영 명령은 `src/app/commands/` 에 두고 `Makefile` 타깃으로 부른다
  (`make create-admin`, `make unlock-account`). 파일 첫머리 docstring 에 목적과 실행 방법을 적는다.
  비밀번호 같은 비밀값은 명령 인자로 받지 않고 입력 창에서 받는다.
  이유: 인자는 셸 기록과 프로세스 목록에 남는다.

### 1.2 `src/app`

```
src/app/
  main.py              # create_app(): 라우터·미들웨어·예외 핸들러 등록만
  api.py               # /api/v1 라우터 집계
  worker.py            # API 서버 안에서 정해진 간격으로 도는 작업. 언제 부를지만 정하고 규칙은 도메인 service 에 둔다 (ADR 0023)
  commands/            # 서버에서 사람이 실행하는 명령 (첫 관리자 만들기, 계정 관리자 잠금 풀기)
  core/                # 도메인을 모르는 공통 코드
    config.py          # Settings
    logging.py         # loguru 설정 (출력 형식, 요청 ID, 표준 logging 통합)
    context.py         # 요청 범위 값 (요청 ID, 요청한 곳의 IP)
    middleware.py      # 요청 ID, 액세스 로그
    exceptions.py      # ApiError 계층 + 예외 핸들러
    responses.py       # ApiResponse, PageData, PageResponse, ok()
    schemas.py         # Schema, RequestSchema 베이스
    pagination.py      # PageQuery, paginate(), to_page_response()
    constants.py       # 앱 전체에서 쓰는 고정 값
  db/
    base.py            # 공통 컬럼 mixin (id, created_at, updated_at)
    config.py          # TORTOISE_ORM 설정, DB 연결 이름
    models/            # 우리 DB 의 모든 Tortoise 모델 — 도메인당 파일 하나
      __init__.py      # 모든 모델 모듈을 모아 Tortoise 에 한 번에 등록
  enums/               # DB 에 저장되거나 여러 레이어가 쓰는 enum — 도메인당 파일 하나 (§1.4)
  lib/                 # 앱을 모르는 순수 함수 (§1.3)
  integrations/        # 외부 서비스 클라이언트 (§1.3)
  health/              # GET /health — 로드밸런서·컨테이너 헬스 체크. 운영용 API 라 router.py, schemas.py 만
  <domain>/            # 도메인 하나 = 폴더 하나, 파일 세트 고정
    router.py
    schemas.py
    service.py
    repository.py
    exceptions.py
    dependencies.py
```

- 새 도메인은 있는 도메인의 모양을 따른다 ([새 도메인 만들기](guide/new-domain.md)). 등록·조회·수정·삭제가 모두 있는
  기준 정보는 `checkup_centers/`, 다른 도메인의 service 를 쓰는 것은 `checkup_result_memos/` 를 본다.
- 로그인·인증은 `auth/`(로그인, 토큰, 2차 인증, 로그인 확인 의존성), `accounts/`(계정), `login_locks/`(로그인 잠금)와
  `lib/` 의 `tokens.py`·`passwords.py`·`totp.py` 에 있다.
- 도메인 폴더에는 위 6개 파일만 둔다. 필요 없는 파일은 만들지 않아도 된다. 이름은 바꾸지 않는다.
  이유: 도메인마다 `apis/`·`routes/`, `schema/`·`dtos/`, `repositories/`·`repository.py` 처럼 모양이 다르면
  "이 도메인의 쿼리는 어디 있나"를 매번 찾아야 한다. 파일 이름이 고정되면 어느 도메인이든 같은 곳을 연다.
- 파일 하나가 400줄을 넘으면 파일을 쪼개지 말고 **하위 도메인으로 폴더를 나눈다**
  (예: `checkup_results/` → `checkup_results/`, `checkup_result_values/`, `checkup_result_uploads/`). 각 폴더는 다시 같은 파일 세트를 갖는다.
  이유: `services/a.py`, `services/b.py` 로 쪼개기 시작하면 구조가 다시 도메인마다 달라진다.
- 도메인 폴더 이름은 복수형 snake_case (`accounts`, `checkup_results`).
- `health/` 는 업무 도메인이 아니라 운영용 API(헬스 체크)다. 그래도 API 이므로 다른 도메인과 같이
  `router.py`·`schemas.py` 에 둔다. 업무 로직과 DB 접근이 없어 service·repository 는 만들지 않는다.
- 모델은 도메인 폴더가 아니라 `db/models/<domain>.py` 에 둔다.
  이유: 도메인 사이 FK·조인이 많고, DB 를 어드민·배치 같은 다른 저장소가 함께 읽는 경우가 많다. 스키마는 한 도메인의 내부 구현이 아니라
  공유 계약이라 한곳에 모은다. Tortoise 는 모델 모듈을 설정에 직접 나열해야 하는데, 한 패키지에 모이면
  등록 누락("model not found")도 사라진다.
  예외: 우리 테이블이 아닌 메시지허브의 `UMS_MSG` 모델은 `integrations/msghub/models.py` 에 둔다. 마이그레이션을 만들지 않는다.

### 1.3 공통 코드는 어디에 두나

`utils.py`, `helpers.py`, `common/`, `misc.py` 같은 이름은 쓰지 않는다. **무엇에 의존하는지**로 위치를 정한다.

| 코드 | 위치 | 예 | import 가능한 것 |
|---|---|---|---|
| 앱을 모르는 순수 함수 | `lib/<주제>.py` | `lib/masking.py`(이름·생년월일 가리기), `lib/timezones.py`(시간대 변환) | 표준 라이브러리, 서드파티만. `app.*` 금지 |
| 앱 전체의 공통 인프라 | `core/` | 응답, 예외, 페이지네이션, 로깅, 설정 | `lib` |
| 외부 서비스 연동 | `integrations/<서비스>/client.py` | `integrations/innerpink/client.py`(AI 서버), `integrations/portone/client.py`(본인인증) | `core`, `lib` |
| 한 도메인에서만 쓰는 로직 | 그 도메인의 `service.py` 안 `_` 함수 | 모델을 응답 모양으로 바꾸기, 감사 기록에 남길 값 만들기 | — |

- 모듈 이름은 내용을 말해야 한다. `lib/utils.py` 가 아니라 `lib/masking.py`.
  이유: `common/`, `helper/`, `utils/` 같은 이름의 폴더는 무엇이든 들어갈 수 있어서, 시간이 지나면 여러 개가 생기고
  같은 기능이 여러 곳에 따로 만들어진다. 이름이 주제를 말하면 이미 있는지 찾을 수 있다.
- **처음에는 쓰는 도메인 안에 둔다. 두 번째 도메인이 필요해질 때 `lib/` 로 옮긴다.**
  이유: 한 곳에서만 쓰는 코드를 미리 공통으로 빼면, 공통 폴더가 한 도메인의 사정으로 채워진다.
- 외부 연동은 도메인 service 가 직접 HTTP 를 부르지 않고 `integrations/` 의 클라이언트를 주입받는다.
  이유: 테스트에서 클라이언트만 바꿔 끼울 수 있고, 인증·재시도·타임아웃이 한곳에 모인다.
  연동 폴더에는 `client.py` 와 함께 필요한 `schemas.py`, `exceptions.py`, `dependencies.py` 를 둔다.
  밖에서 정한 모양이 더 있으면 파일을 더한다 (AI 서버 콜백 응답 `innerpink/callbacks.py`, 메시지허브 테이블 `msghub/models.py`).
- 표준 라이브러리 이름과 같은 모듈 이름(`lib/datetime.py`, `lib/json.py`)은 쓰지 않는다.

```
❌ common/utils.py          # 날짜 변환, 이름 가리기, 외부 호출이 한 파일에
❌ checkup_centers/helpers.py   # 이름만 보고 무엇이 들어 있는지 알 수 없다
❌ lib/date_utils.py        # "utils" 는 주제가 아니다

✅ lib/timezones.py         # 시간대 변환 (KST, to_kst, kst_day_range)
✅ lib/masking.py           # 개인정보 가리기
✅ integrations/portone/client.py
✅ checkup_centers/service.py 안의 _to_list_item()   # 센터 목록에서만 쓰는 변환
```

### 1.4 enum 과 상수

**enum 위치**

| enum | 위치 |
|---|---|
| DB 에 저장되거나 모델·스키마·service 가 함께 쓰는 것 (유소견 상태, 계정 롤) | `enums/<domain>.py` |
| 목록 조회 조건으로 쓰는 것 (날짜 조회 기준) | `enums/<domain>.py` |

- `enums/` 는 `app` 의 다른 패키지를 import 하지 않는다. `db.models`, 스키마, service 가 모두 import 하기 때문이다.
- **같은 뜻의 enum 은 한 번만 정의한다.**
  이유: 발송 상태 enum 이 여러 곳에 따로 정의되면 값을 하나 추가할 때 어느 것을 고쳐야 하는지 알 수 없고,
  고치지 않은 쪽은 새 값을 모른 채 동작한다.

**enum 작성법**

```python
# ❌ 정수 값, Enum 접미어 — DB 에 2 가 보이면 누가 쓴 메모인지 코드를 찾아봐야 한다
class MemoWriterTypeEnum(IntEnum):
    ADMIN = 1
    HOSPITAL = 2


# ✅ enums/checkup_results.py
class MemoWriterType(StrEnum):
    ADMIN = "ADMIN"
    HOSPITAL = "HOSPITAL"
```

- `StrEnum` 을 쓰고, 값은 멤버 이름과 같은 `UPPER_SNAKE_CASE` 문자열로 한다. DB 에는 `CharEnumField` 로 저장한다.
  이유: DB 를 직접 조회하거나 로그·API 응답을 볼 때 `2` 보다 `"HOSPITAL"` 이 뜻을 바로 알려 준다.
  정수 enum 은 중간에 값을 끼워 넣거나 순서를 바꿀 때 기존 데이터와 어긋나기 쉽다.
- 클래스 이름은 단수형 PascalCase, `Enum` 접미어를 붙이지 않는다 (`MemoWriterType`, `MemoWriterTypeEnum` ✗).
- 값 **추가**는 자유롭다. 값 **이름 변경·삭제**는 DB 데이터와 클라이언트가 모두 깨지므로 마이그레이션과
  클라이언트 배포 계획이 있어야 한다 (ADR 대상).
- 정수 값이 외부 규격으로 정해진 경우에만 `IntEnum` 을 쓰고, 그 이유를 docstring 에 적는다.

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

- 모델 쿼리는 repository 에서만 한다. service 가 `CheckupCenter.filter()` 를 부르지 않는다.
  Tortoise 는 모델 자체가 쿼리 API 라서([Active Record](guide/glossary.md#active-record)) import 구조로는
  막을 수 없다 — 리뷰로 지킨다.
- **테이블마다 [소유 도메인](guide/glossary.md#table-owner)이 하나다.** 쓰기(생성·수정·삭제)는 소유 도메인의
  repository 에서만 한다. 다른 도메인 테이블은 목록 조회용 조인·읽기만 한다.
  이유: 쓰기는 상태 검사 같은 그 도메인의 규칙을 거쳐야 한다. 조인까지 막으면 [N+1 조회](guide/glossary.md#n-plus-1)가 생긴다.
- 다른 도메인의 **동작**(감사 기록 남기기, 볼 수 있는 센터 찾기 등)이 필요하면 그 도메인의 service 를 주입받는다.
  다른 도메인의 repository 는 import 하지 않는다.
- 다른 도메인의 schemas 는 그 도메인 service 가 돌려준 값의 타입 힌트로만 쓴다. 자기 요청·응답 스키마에
  품거나 상속하지 않고, 필요한 필드만 가진 자기 스키마를 만든다 (`SmallCheckupMiddleSummary`).
  이유: 스키마는 그 도메인 API 의 외부 계약이다. 품으면 다른 도메인 API 가 바뀔 때 내 API 응답도 말없이 바뀐다.
- **예외: 로그인 확인.** 어느 도메인의 router 든 `auth/dependencies.py` 의 `get_current_account`·`get_current_admin`·
  `get_current_account_manager`·`get_current_account_before_password_change` 와 그 타입 `auth/schemas.py` 의 `CurrentAccount` 를 바로 쓴다.
  기본은 `get_current_account` 다. 비밀번호를 바꿔야 하는 계정과 2차 인증을 등록해야 하는 관리자를 막는다.
  둘 다 막지 않는 `get_current_account_before_password_change` 는
  비밀번호를 바꾸기 전에도 써야 하는 API(비밀번호 변경, 로그아웃, 내 정보)에만 쓴다.
  2차 인증 등록 API 는 `auth` 안에서 `get_current_account_before_totp_setup`(비밀번호 변경만 먼저 요구)을 쓴다.
  `get_current_account_manager` 는 계정 관리 권한이 있는 관리자만 쓰는 API(계정 만들기 등)에 쓴다. `auth` 의 service·repository 는 여전히 쓰지 않는다.
  이유: 로그인 확인은 모든 API 가 거치는 입구다. 도메인마다 service 를 거쳐 감싸면 같은 코드만 늘어난다.
- 패키지별로 import 할 수 있는 것의 전체 표와 각 규칙의 이유는 ADR 0008 (`docs/decisions/0008-모듈-경계와-의존-방향.md`).
- ORM 모델은 응답으로 바로 내보내지 않는다. 항상 `XxxResponse` 로 바꾼다.
  이유: 컬럼을 추가했을 때 API 응답이 함께 바뀌는 사고를 막는다.
- 이 방향은 `import-linter` 와 아키텍처 테스트가 검사한다(§14).

**예시 1 — 업무 판단은 service 에서**

```python
# ❌ router 가 판단하고 DB 를 직접 만진다
@router.get("/{centerId}")
async def get_checkup_center(center_id: int) -> ApiResponse[CheckupCenterResponse]:
    center = await CheckupCenter.get_or_none(id=center_id)
    if center is None:
        raise HTTPException(status_code=404, detail="센터 없음")
    return ok(center)


# ✅ router 는 넘기고 감싸기만 한다
@router.get(
    "/{centerId}",
    response_model=ApiResponse[CheckupCenterResponse],
    status_code=status.HTTP_200_OK,
    summary="센터 상세",
)
async def get_checkup_center(
    center_id: Annotated[int, Path(alias="centerId", description="센터 번호")],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[CheckupCenterResponse]:
    return ok(await service.get_checkup_center(center_id))


# ✅ service 가 규칙을 판단하고, 쿼리는 repository 에 맡긴다
async def get_checkup_center(self, center_id: int) -> CheckupCenterResponse:
    center = await self.repository.get_checkup_center(center_id)
    if center is None:
        raise CheckupCenterNotFoundError()
    return _to_response(center)
```

**예시 2 — 다른 도메인이 필요할 때**

```python
# ❌ 메모 service 가 감사 기록 repository 로 직접 쓴다
#    → 감사 기록 도메인의 "요청 ID 붙이기", "브라우저 정보 길이 맞추기" 규칙을 건너뛴다
from app.audit_logs.repository import AuditLogRepository

await self.audit_log_repository.create_audit_log(data)


# ✅ 감사 기록 도메인의 service 를 주입받아 부른다 (checkup_result_memos/service.py 를 줄인 것)
class CheckupResultMemoService:
    def __init__(
        self,
        repository: CheckupResultMemoRepository,
        center_service: CheckupCenterService,
        audit_service: AuditLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.audit_service = audit_service

    async def create_memo(self, ...) -> MemoListResponse:
        async with in_transaction(DEFAULT_CONNECTION):
            memo = await self.repository.create_memo(
                dispatch.id, account.id, writer_type, request.memo
            )
            await self.audit_service.record(AuditEntry(...))
```

**예시 3 — 다른 도메인의 스키마를 응답에 넣고 싶을 때**

```python
# ❌ 중분류 API 의 응답 스키마를 그대로 품는다
#    → 중분류 API 에 필드가 추가되면 소분류 목록 응답도 말없이 바뀐다
class SmallCheckupListItem(Schema):
    id: int
    middle_checkup: MiddleCheckupResponse


# ✅ 소분류 목록에 필요한 필드만 가진 자기 스키마를 만든다 (small_checkups/schemas.py)
class SmallCheckupMiddleSummary(Schema):
    id: int = Field(description="중분류 번호")
    name: str = Field(description="중분류 이름")


class SmallCheckupListItem(Schema):
    id: int = Field(description="소분류 번호")
    middle_checkup: SmallCheckupMiddleSummary = Field(description="중분류")
```

## 3. API 설계

- 경로: `/api/v1/<리소스>`. 리소스는 **복수형 명사, kebab-case** (`/api/v1/checkup-results`).
  동작은 HTTP 메서드로 표현한다. `/getCenter`, `/accounts/create` 같은 동작형 경로는 쓰지 않는다.
- 하위 리소스는 한 단계까지만 중첩한다: `/api/v1/checkup-results/{checkupResultId}/memos`.
- 생성·조회·수정·삭제로 표현되지 않는 동작(승인, 재발송)은 **그 동작의 결과를 리소스로** 보고 `POST` 한다:
  열람 사유 등록 → `POST /api/v1/checkup-results/{checkupResultId}/access-reasons`.
  이유: 동사를 경로에 넣기 시작하면 `/cancel`, `/doCancel`, `/cancelSend` 처럼 사람마다 다르게 짓는다.
- 아래 경로는 예외다. 새 API 는 위 규칙을 따른다.

  | 예외 | 쓰는 곳 |
  |---|---|
  | 동사 경로 | 인증 동작(`/auth/login`·`refresh`·`restore`·`logout`, `/auth/totp/setup`·`confirm`), 예약 취소(`…/send-schedule/cancel`, `…/send-reservation/cancel`) |
  | 단수 이름 | 하나에 하나만 딸린 것: 검진 결과의 `evaluation`, 판정의 `send-schedule`·`doctor-note`·`guide`·`alimtalk-preview`, 추적관찰 보고서의 `send-reservation`, 소분류의 `criteria`, 계정의 `status`·`password`·`totp`·`lock`. 그 밖에 `/small-checkups/result-input` |
  | 두 단계 중첩 | 유소견 검사별 확정과 발송일 지정(`/checkup-results/{checkupResultId}/evaluations/review`·`send-schedules`), 유소견 발송 예약 취소(`/checkup-results/{checkupResultId}/evaluations/{evaluationId}/send-schedule/cancel`), 유소견 검사의 의료진 소견·방문 전 안내·알림톡 미리보기(`/checkup-results/{checkupResultId}/evaluations/{evaluationId}/doctor-note`·`guide`·`alimtalk-preview`), 유소견의 발송 예약 이력과 재판정(`/checkup-results/{checkupResultId}/evaluation/send-schedule-logs`·`regeneration`), 수검자 보고서(`/examinee-reports/follow-up/{reportKey}/report`) |
  | AI 서버 콜백 | `/result/evaluation/callback/success`·`failure`. AI 서버와 맞춘 경로다 (ADR 0022) |

- 경로·쿼리 파라미터 이름은 camelCase (`/checkup-centers/{centerId}`, `?page=1&size=20&isOperation=true`).
  쿼리 값에 칸 이름이 들어가면(정렬 기준 등) 값도 camelCase 로 받는다 (`?sortBy=createdAt`).
  모르는 쿼리 이름(snake_case 포함)이 오면 400 `VALIDATION_ERROR` 로 거절한다 (§4 키 이름).

```
❌ GET  /api/v1/getCenter                 동사 + camelCase
❌ POST /api/v1/accounts/create           동작을 경로에
❌ GET  /api/v1/checkupResult/3           단수형 + camelCase
❌ GET  /api/v1/checkup-centers/1/accounts/5/logs/2   두 단계 넘게 중첩

✅ GET    /api/v1/checkup-centers/{centerId}
✅ POST   /api/v1/accounts
✅ GET    /api/v1/checkup-results/{checkupResultId}/memos
✅ POST   /api/v1/checkup-results/{checkupResultId}/access-reasons
```

| 동작 | 메서드 | 성공 상태 |
|---|---|---|
| 목록 | `GET /checkup-centers` | 200 |
| 단건 | `GET /checkup-centers/{centerId}` | 200 |
| 생성 | `POST /checkup-centers` | 201 |
| 부분 수정 | `PATCH /small-checkups/{smallCheckupId}` | 200 |
| 통째로 바꾸기 | `PUT /checkup-centers/{centerId}` | 200 |
| 삭제 | `DELETE /checkup-centers/{centerId}` | 204 (본문 없음) |

- 새 리소스 하나를 만드는 것이 아닌 `POST`(로그인, 발송 예약과 취소, 유소견 확정과 재판정, 일괄 등록)는 200 이다.
- 메모 쓰기와 지우기는 바뀐 메모 목록을 돌려주므로 둘 다 200 이다.

- `PUT` 은 모든 칸을 받아 통째로 바꾸는 경우에만 쓴다. 일부만 받는 수정은 `PATCH`.
- `PATCH` 는 값이 있는 필드만 바꾼다. 보내지 않거나 `null` 인 필드는 그대로 둔다
  (service 에서 `request.model_dump(by_alias=False, exclude_none=True)`). 값을 비워야 하는 필드가 생기면 그 API 에서 따로 정한다.
  코드 안에서 스키마를 dict 로 바꿀 때는 `by_alias=False` 를 준다. 주지 않으면 camelCase 키가 나온다 (§4 키 이름).
- 모든 라우트에 `response_model`, `status_code`, `summary` 를 명시한다. 파일을 내려주는 라우트는 `response_model` 대신
  `response_class` 를 쓴다. `tags` 는 라우터 단위로 지정한다.
  이유: Swagger 가 프론트와의 계약서다. 빠진 라우트는 문서에서 응답 모양을 알 수 없다.

## 4. 응답 형식 `[팀 계약]`

파일 내려받기와 204 를 뺀 모든 성공·실패 응답은 공통 `ApiResponse` 모양이다
(실제 데이터를 공통 틀로 감싼 [envelope](guide/glossary.md#envelope)).

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "c0a8…"},
  "success": true,
  "data": {"id": 1, "name": "…", "createdAt": "2026-10-27T15:00:00+09:00"},
  "error": null
}
```

- **키 이름: 밖은 camelCase, 안은 snake_case.** 응답(envelope, `data` 안), 요청 본문, 쿼리·경로 파라미터 이름,
  검증 오류의 칸 위치, API 문서(Swagger)는 camelCase 다. 파이썬 코드와 DB 는 snake_case 를 그대로 쓴다.
  이유: 화면(JavaScript)의 이름 규칙과 같아 화면 코드에서 키를 바꾸지 않아도 된다.
  - 바꾸는 곳은 스키마 베이스 한 곳이다: `core/schemas.py` 의 `Schema` 가 camelCase 별칭을 자동으로 만든다
    (`alias_generator=to_camel`). 필드마다 `alias` 를 적지 않는다.
  - 요청 본문·쿼리 스키마(`RequestSchema`)는 camelCase 이름만 받고, snake_case 나 정의하지 않은 이름이 오면 400 이다.
    코드 안에서 만들 때는 `XxxRequest.model_validate({...}, by_name=True)` 로 snake_case 이름을 넘긴다.
  - 스키마가 아닌 dict(에러 `details` 등)는 자동으로 바뀌지 않는다. 키를 camelCase 로 적는다.
  - 경로 파라미터는 스키마가 아니라서 `Path(alias="centerId")` 로 이름을 정하고 경로에도 같은 이름을 쓴다.
- 예외: AI 서버(이너핑크)와 주고받는 요청·콜백은 이 형식을 쓰지 않고 AI 서버와 정한 모양을 쓴다 (ADR 0022).
  이유: AI 서버와 맞춘 외부 계약이라 Pathway 가 혼자 바꿀 수 없다.
- `version` 은 `<서비스 이름>Api/<메이저 버전>` 이다. `Settings.api_version` 으로 정한다.
- router 는 `ApiResponse[CheckupCenterResponse]` 를 `response_model` 로 쓰고 `ok(data)` 헬퍼로 감싼다.
  `meta.requestId` 는 헬퍼가 채운다 — 라우터가 직접 넣지 않는다.
- 목록 응답의 `data` `[팀 계약]`:

  ```json
  {"items": [...], "pageData": {"page": 1, "pages": 5, "size": 20, "total": 93}}
  ```

  이유: 목록 화면의 페이지 처리를 클라이언트가 한 가지 코드로 하기 위해서다.
- 페이지 없이 전체를 주는 목록(선택지 등)은 `data` 에 배열을 그대로 넣는다: `ok(list[XxxResponse])`.
  `{"groups": [...]}` 처럼 이름 있는 칸으로 감싸지 않는다.
- 페이지 파라미터는 `?page=1&size=20`, size 최대 100. `core/pagination.py` 를 쓴다:
  목록 쿼리 스키마는 `PageQuery` 를 상속해 검색 조건과 페이지 칸을 한 스키마로 받는다.
  router 는 `Annotated[XxxListQuery, Query()]` 로 받고, repository 는 `paginate(queryset, query)`,
  service 는 `to_page_response(page, XxxResponse.model_validate)` 로 응답을 만든다.
  이유: 페이지 칸을 따로 받으면, 모르는 쿼리 이름을 거절하는 쿼리 스키마가 `page`·`size` 도 거절한다.
  응답 칸 이름이 모델과 다르면 한 건을 바꾸는 함수를 넘긴다: `to_page_response(page, _to_list_item)`.
  이유: 칸 이름이 다른 목록도 페이지 정보를 직접 조립하지 않게 한다.
  목록에 다른 칸을 더하는 응답(탭·상태별 건수가 있는 유소견 현황·추적관찰 목록)은 `items`, `pageData` 를 가진 자기 스키마를 만든다.

## 5. 에러

### 5.1 응답 `[팀 계약]`

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "c0a8…"},
  "success": false,
  "data": null,
  "error": {
    "code": "CENTER_NOT_FOUND",
    "message": "센터를 찾을 수 없습니다.",
    "details": null
  }
}
```

- `error.code` 는 에러를 구분하는 문자열 코드다 (`UPPER_SNAKE_CASE`).
  이유: 클라이언트가 `message` 문구로 분기하면 문구를 다듬을 때마다 화면이 깨진다. 숫자 코드(`"4000181"`)는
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

- 422 는 Pydantic 의 `ValidationError` 와 헷갈리지 않도록 `BusinessRuleError` 라고 부른다 (ADR 0005).
- 요청 검증 실패(`RequestValidationError`)는 **400**, `code: "VALIDATION_ERROR"`, `details` 에 필드 오류 `[팀 계약]`.
  `details` 의 한 줄은 `{"location": ["body", "groupName"], "message": "…", "type": "string_too_long"}` 이다.
  위치의 칸 이름은 camelCase, 요청 값은 되돌려 보내지 않는다. pydantic 의 키 이름(`loc`, `msg`)은 약어라 풀어 쓴다 (§7.1).
- 도메인 예외는 도메인의 `exceptions.py` 에서 위 클래스를 상속해 만들고, `code` 와 `message` 를 클래스 속성으로 고정한다.

  ```python
  class CheckupCenterNotFoundError(NotFoundError):
      code = "CENTER_NOT_FOUND"
      message = "센터를 찾을 수 없습니다."
  ```

- 예외 이름은 `<대상><상황>Error`, 코드는 같은 뜻의 `UPPER_SNAKE_CASE`.
- 처리되지 않은 예외는 500 으로 바꾸고, ERROR 로그로 남기고, 응답에는 일반 문구만 보낸다.
- 라우터 미매칭 404, 405 도 같은 형식으로 바꾼다.
- 쓰지 않는 것: `HTTPException`(라우터 포함), 숫자 에러 코드, `errors.json` 같은 외부 코드 표.
  이유: 예외 계층이 여러 개 섞이면 같은 상황("없음")이 엔드포인트마다 다른 상태 코드와 다른 응답 모양으로 나간다.
  계층이 하나면 예외 핸들러 한 곳이 모든 에러를 같은 모양으로 바꾼다.
  예외: AI 서버 콜백의 오류는 AI 서버와 맞춘 숫자 코드(`"4010001"`)와 본문을 쓴다. `InnerpinkCallbackError` 를 상속하고
  콜백 라우트가 직접 응답으로 바꾼다 (`integrations/innerpink/callbacks.py`, ADR 0022).

### 5.3 레이어별 책임

- repository 에서 한 건을 찾는 메서드(`get_<entity>`, `find_<entity>`)는 없으면 `None` 을 돌려준다. raise 하지 않는다.
  "없음"을 오류로 볼지는 service 가 정한다.
- service 가 DB 예외를 도메인 예외로 바꾼다: `IntegrityError` → `ConflictError` 하위 예외,
  `OperationalError` → 그대로 올려 500.

```python
# ❌ service 가 HTTP 를 안다 — service 를 배치 작업이나 다른 service 에서 부를 때도 HTTP 예외가 나온다
from fastapi import HTTPException

async def get_checkup_center(self, center_id: int) -> CheckupCenterResponse:
    center = await self.repository.get_checkup_center(center_id)
    if center is None:
        raise HTTPException(status_code=404, detail="not found")


# ❌ repository 가 "없음"을 오류로 정한다 — 없는 게 정상인 경우(중복 검사)에도 try/except 가 필요해진다
async def get_checkup_center(self, center_id: int) -> CheckupCenter:
    return await CheckupCenter.get(id=center_id)          # 없으면 DoesNotExist


# ✅ repository 는 None, service 가 도메인 예외, 응답 변환은 예외 핸들러가 한다
async def get_checkup_center(self, center_id: int) -> CheckupCenter | None:      # repository
    return await CheckupCenter.get_or_none(id=center_id)


async def get_checkup_center(self, center_id: int) -> CheckupCenterResponse:     # service
    center = await self.repository.get_checkup_center(center_id)
    if center is None:
        raise CheckupCenterNotFoundError()
    return _to_response(center)


# ✅ DB 제약 위반을 도메인 예외로 바꾼다
async def create_checkup_center(self, request: CheckupCenterCreateRequest, ...) -> CheckupCenterResponse:
    try:
        async with in_transaction(DEFAULT_CONNECTION):
            center = await self.repository.create_checkup_center(CheckupCenterCreateData(...))
            ...
    except IntegrityError as error:
        raise CenterCodeDuplicatedError() from error
    return await self.get_checkup_center(center.id)
```

## 6. 의존성 주입

[의존성 주입](guide/glossary.md#di)은 필요한 객체를 스스로 만들지 않고 밖에서 받는 것이다.
`Annotated` 를 쓰되 **타입 별칭은 만들지 않는다.** 주입 대상이 시그니처에 그대로 보이게 한다.

```python
# checkup_centers/dependencies.py
def get_checkup_center_repository() -> CheckupCenterRepository:
    return CheckupCenterRepository()


def get_checkup_center_service(
    repository: Annotated[CheckupCenterRepository, Depends(get_checkup_center_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
) -> CheckupCenterService:
    return CheckupCenterService(repository, audit_service)


# checkup_centers/router.py
async def get_checkup_center(
    center_id: Annotated[int, Path(alias="centerId", description="센터 번호")],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[CheckupCenterResponse]:
    return ok(await service.get_checkup_center(center_id))
```

```python
# ❌ 별칭 — 시그니처만 봐서는 무엇이 어떻게 주입되는지 알 수 없다
CenterServiceDep = Annotated[CheckupCenterService, Depends(get_checkup_center_service)]
async def get_checkup_center(center_id: int, service: CenterServiceDep) -> ...

# ❌ 기본값 방식 — FastAPI 밖에서 함수를 부르면 service 자리에 Depends 객체가 들어간다
async def get_checkup_center(
    center_id: int, service: CheckupCenterService = Depends(get_checkup_center_service)
) -> ...

# ❌ 함수 안에서 직접 생성 — 테스트에서 바꿔 끼울 수 없다
async def get_checkup_center(center_id: int) -> ...:
    service = CheckupCenterService(CheckupCenterRepository(), ...)
```

- 이유: `Annotated` 는 FastAPI 공식 권장 방식이고 함수를 FastAPI 밖에서 호출할 때도 타입이 맞는다.
  별칭은 쓰지 않는다 — 디버깅할 때 별칭 정의를 따라가지 않고 시그니처만 보고 무엇이 주입되는지 알아야 한다 (ADR 0007).
- 팩토리 이름은 `get_<도메인>_service`, `get_<도메인>_repository`.

## 7. 네이밍

### 7.1 일반

| 대상 | 규칙 | 예 |
|---|---|---|
| 모듈·함수·변수 | snake_case | `create_memo` |
| 클래스 | PascalCase | `CheckupCenterService` |
| 상수 | UPPER_SNAKE_CASE, 모듈 상단 | `MAX_PAGE_SIZE = 100` |
| 모듈 밖에서 쓰지 않는 것 | `_` 접두어 | `_to_response()` |
| bool | `is_`, `has_`, `can_` 접두어 | `is_active` |
| 시각(datetime) | `_at` 접미어 | `logged_in_at` |
| 날짜(date) | `_date` 접미어 | `send_date` |
| 개수 | `_count` 접미어 | `failed_count` |

- 약어를 만들지 않는다 (`req`, `res`, `cnt`, `qs` 금지; `request`, `response`, `count`, `queryset`).
  예외: `id`, `url`, `api`, `db`.

```python
# ❌
def calc(req, flag):           # 무엇을 계산? flag 가 True 면?
    cnt = len(req.itms)
    dt = datetime.now()        # 날짜? 시각? 어느 시간대?
    d = 3                      # 3 이 무슨 뜻?

# ✅
SEND_RETRY_DAYS = 3

def oldest_send_date(now: datetime, send_time: time) -> date:
    today = now.astimezone(KST).date()
    is_today_over = ...
```

- 매직 넘버는 상수로 뺀다 (Ruff `PLR2004` 는 켜지 않는다 — 리뷰로 본다).

### 7.2 스키마

| 용도 | 이름 |
|---|---|
| 생성 요청 본문 | `CheckupCenterCreateRequest` |
| 수정 요청 본문 | `CheckupCenterUpdateRequest` |
| 목록 쿼리 파라미터 | `CheckupCenterListQuery` |
| 응답 | `CheckupCenterResponse` |
| 목록의 한 줄 | `CheckupCenterListItem` |
| service ↔ repository 전달용 | `CheckupCenterCreateData` (frozen dataclass) |

- `DTO`, `ReqDTO`, `ResDTO` 접미어는 쓰지 않는다.

### 7.3 메서드

repository:

| 이름 | 반환 |
|---|---|
| `get_<entity>(id)` | 모델 또는 `None` |
| `get_<entity>_by_<field>(value)` | 모델 또는 `None` |
| `find_<entity>(...)` | 모델 또는 `None` |
| `find_<entities>(...)` | `list[모델]` |
| `find_<entities>_paged(params, ...)` | 페이지 |
| `exists_<entity>(...)` | `bool` |
| `count_<entities>(...)` | `int` |
| `create_<entity>(data)` / `update_<entity>(model, data)` / `delete_<entity>(model)` | 모델 / 모델 / `None` |

- 한 건은 `get_` 이나 `find_` 를 쓴다. 한 건이면 단수, 여러 건이면 복수 이름으로 구분한다
  (`find_dispatch`, `find_send_schedules`).
- 상태를 바꾸거나 여러 칸을 정해진 대로 바꾸는 메서드는 그 동작 이름을 쓴다: `cancel_send_schedule`, `claim_send_schedule`,
  `mark_send_schedule_registered`, `reset_password`.
  이유: `update_send_schedule` 이면 취소인지 완료인지 이름만으로 알 수 없다.
- 엔티티 이름 없는 `get`, `create` 는 쓰지 않는다.
  이유: `update_checkup_center(` 으로 검색하면 호출부를 바로 찾을 수 있어야 한다.

service:

| 이름 | 동작 |
|---|---|
| `get_<entity>(id)` | 없으면 `<Entity>NotFoundError` raise |
| `list_<entities>(query, params)` | 페이지 또는 목록 |
| `create_<entity>(request)` | 생성 후 응답 스키마 반환 |
| `update_<entity>(id, request)` | |
| `delete_<entity>(id)` | |

- 같은 `get_checkup_center` 가 repository 에서는 `None` 을, service 에서는 예외를 낸다. 레이어가 다르므로 의도된 차이다.
- router 함수 이름은 호출하는 service 메서드와 같게 짓는다.

## 8. 스키마 (Pydantic v2)

- 모든 스키마는 `core/schemas.py` 의 `Schema` 를 상속한다 (`from_attributes=True`).
  요청 스키마는 `RequestSchema` (`extra="forbid"`) 를 상속한다 — 오타 난 필드를 조용히 버리지 않는다.
- 모든 필드에 `Field(description=...)` 를 단다. Swagger 가 계약서다.
- `class Config`, `.dict()`, `@validator` 같은 v1 문법은 쓰지 않는다 (`model_config`, `.model_dump()`, `@field_validator`).

## 9. DB · 모델

- 모든 모델은 `db/base.py` 의 mixin 을 상속한다: `id` BigInt PK, `created_at`, `updated_at`.
  이유: 모든 테이블이 같은 PK 타입과 생성·수정 시각을 가지면 조인과 이력 추적이 일관된다.
- `class Meta: table = "<복수형_snake_case>"` 를 항상 명시한다 (`accounts`, `checkup_results`).
  이유: Tortoise 기본값(클래스 이름 소문자)에 맡기면 클래스 이름을 바꿀 때 테이블 이름도 바뀐다.
- [마이그레이션](guide/glossary.md#migration)은 Tortoise 내장 CLI 로 만든다 (`make makemigrations`, `make migrate`).
  생성된 파일은 손으로 고치지 않는다. 데이터 변환이 필요하면 `RunPython`/`RunSQL` 마이그레이션을 따로 만든다.
  모든 환경이 같은 값을 쓰는 기초 데이터도 마이그레이션으로 넣고, 값은 `migrations/base_data/` 에 둔다 (ADR 0003).
  있는 테이블에 외래키 칸을 추가하면 외래키 제약도 `RunSQL` 마이그레이션으로 따로 건다 (ADR 0003).
  이유: Tortoise 의 MySQL `AddField` 는 칸만 만들고 제약을 오류 없이 빠뜨린다.
- [트랜잭션](guide/glossary.md#transaction)은 service 에서 `in_transaction(DEFAULT_CONNECTION)` 으로 연다. repository 는 트랜잭션을 열지 않는다.
  이유: "메모 저장 + 감사 기록"처럼 무엇을 한 묶음으로 할지는 업무 규칙이다. repository 는 그 묶음을 모른다.
- 트랜잭션에는 우리 DB 연결 이름 `DEFAULT_CONNECTION`(`app/db/config.py`)을 준다.
  이유: 메시지허브(msg_hub) 연결이 함께 있어, 이름 없이 열면 Tortoise 가 어느 DB 인지 몰라 실패한다.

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

- 이유: 저장 기준이 서버·컨테이너·DB 세션 설정에 따라 달라지면 같은 코드가 다른 값을 저장한다.
  기준을 UTC 하나로 고정하고, 변환은 API 경계(`core/schemas.py` 의 공통 datetime 타입) 한 곳에서만 한다.
- 응답에 오프셋을 붙이는 이유: 오프셋 없는 문자열은 받는 쪽이 어느 시간대로 해석할지 알 수 없다.
- 응답 시각은 **초 단위까지**만 쓴다 (`2026-10-27T15:00:00+09:00`). 마이크로초(`.123456`)는 내보내지 않는다.
  이유: JavaScript `Date` 의 표준 형식은 소수점 이하 3자리까지라, 6자리는 브라우저마다 해석이 다를 수 있다.
- 웹이 지킬 것:
  - 시각 문자열은 `new Date(...)` 로 읽으면 정확한 순간이 된다. 화면에 표시할 때는 **항상 `timeZone: "Asia/Seoul"` 을 지정**한다
    (`toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })`). 지정하지 않으면
    브라우저를 연 컴퓨터의 시간대에 따라 다르게 보인다.
  - 날짜만 있는 값(`"2026-10-27"`)은 `new Date()` 로 바꾸지 않고 문자열 그대로 쓴다. `new Date("2026-10-27")` 은
    UTC 자정으로 해석되어, 한국보다 느린 시간대에서는 하루 전날로 보인다.
- KST 는 `lib/timezones.py` 의 `KST` 상수 하나만 쓴다. 코드 곳곳에서 `ZoneInfo("Asia/Seoul")` 을 새로 만들지 않는다.
- **날짜만 있는 값**(생년월일, 발송일)은 `DateField` (`DATE`) 로 저장하고 시간대 변환을 하지 않는다.
  이유: 날짜를 자정 datetime 으로 저장하고 UTC 로 바꾸면 하루 전날로 보인다 (10/27 00:00 KST = 10/26 15:00 UTC).
  예외: 검진일(`checkup_results.checkup_date`)은 `DatetimeField` 다. 날짜로 받아 그날 0시(KST)로 저장하고,
  보여 주거나 비교할 때 KST 로 바꾼다.
- "오늘", "이번 달" 같은 조회는 **KST 경계를 UTC 범위로 바꿔** `__gte` / `__lt` 로 조회한다.
  `DATE(created_at)` 처럼 SQL 에서 자르지 않는다 — 날짜가 UTC 기준이 되고 인덱스도 타지 못한다.

```python
# ❌ 서버 시간대에 따라 값이 달라진다
created_at = datetime.now()
expires_at = datetime.utcnow() + timedelta(days=7)    # naive — UTC 인지 알 수 없다

# ❌ 날짜를 datetime 으로 — 10/27 이 UTC 로 바뀌면 10/26 15:00 이 된다
send_date = fields.DatetimeField()

# ❌ SQL 에서 날짜로 자르기 — UTC 기준 날짜가 되고, 인덱스도 못 쓴다
#    WHERE DATE(created_at) = '2026-10-27'


# ✅
created_at = datetime.now(UTC)
send_date = fields.DateField()

start, end = kst_day_range(date(2026, 10, 27))        # lib/timezones.py — KST 하루를 UTC 범위로
await AuditLog.filter(created_at__gte=start, created_at__lt=end)
```

## 10. 비동기

- I/O 는 `async def` 와 async 드라이버로 한다.
- `async def` 안에서 `time.sleep`, `requests` 등 블로킹 호출 금지 (Ruff `ASYNC` 가 잡는다).
- 블로킹 라이브러리를 꼭 써야 하면 `run_in_threadpool` 로 감싼다.

## 11. 로깅

loguru 를 쓴다. 출력 형식과 요청 ID 는 `core/logging.py` 가 한곳에서 설정하므로, 코드에서는 `logger` 를 import 해서 쓰기만 한다 (ADR 0009).

```python
from loguru import logger

logger.info("memo_created", checkup_result_id=checkup_result_id, account_id=account.id)
```

- 메시지는 **이벤트 이름**만 쓴다: snake_case, `<대상>_<과거분사>` (`memo_created`, `innerpink_request_failed`). 값은 키워드 인자로 넘긴다.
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
# ❌ 문장으로 남긴다 — "검진 결과 123 의 로그"를 검색·집계할 수 없다
logger.info(f"검진 결과 {checkup_result_id} 유소견 확정")

# ❌ 개인정보를 남긴다
logger.info("examinee_identity_verified", name=name, phone=phone)

# ❌ 예외를 삼키고 문자열만 남긴다 — 스택이 사라진다
except InnerpinkRequestError as error:
    logger.error(str(error))


# ✅ 이벤트 이름 + 필드, 번호만
logger.info("evaluation_reviewed", checkup_result_id=checkup_result_id, account_id=account.id)

# ✅ 예외는 스택과 함께 — loguru 는 opt(exception=True) 또는 logger.exception()
except Exception:
    logger.opt(exception=True).error("health_age_fill_failed", checkup_result_id=checkup_result_id)
```

## 12. 설정

- 설정은 `core/config.py` 의 `Settings` 에서만 읽는다. 다른 곳에서 `os.environ` 을 읽지 않는다.
- 환경 변수 이름은 `UPPER_SNAKE_CASE`, `Settings` 필드는 같은 이름의 snake_case.
- 새 설정을 추가하면 `.env.example` 에 예시 값과 함께 추가한다. 실제 시크릿은 쓰지 않는다.

```python
# ❌ 아무 데서나 환경 변수를 읽는다 — 어떤 설정이 있는지 한곳에서 볼 수 없고, 오타는 실행 중에야 터진다
timeout = int(os.environ.get("PORTONE_TIMEOUT", "5"))

# ✅ Settings 에 타입과 기본값을 선언하고, 주입받아 쓴다
class Settings(BaseSettings):
    portone_read_timeout_seconds: float = Field(default=10, gt=0)

def get_portone_client(settings: Annotated[Settings, Depends(get_settings)]) -> PortoneClient:
    return PortoneClient(read_timeout_seconds=settings.portone_read_timeout_seconds, ...)
```

## 13. 테스트

- `tests/unit/<domain>/`, `tests/integration/<domain>/` 로 도메인 구조를 따라간다.
  예시는 `tests/unit/checkup_centers/`, `tests/integration/checkup_centers/`.
- 테스트 이름: `test_<동작>_<조건>_<결과>` (`test_get_checkup_center_unknown_id_returns_404`).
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
✅ [버그수정] 센터 목록의 운영 여부 필터가 무시되던 문제
❌ fix: 센터 목록 필터          말머리 형식이 아님
❌ [FIX] 센터 목록 필터          정해진 말머리가 아님
❌ [버그수정]센터 목록 필터      말머리 뒤에 공백 없음
```

- 이유: 말머리로 커밋 기록을 종류별로 모아 볼 수 있어야 한다 ("이번 배포에 들어간 버그 수정만").
- git 이 만드는 Merge·Revert 메시지는 그대로 둔다.
- 말머리를 바꾸려면 `.pre-commit-config.yaml` 의 `commit-message-prefix` 정규식과 이 표를 함께 고친다.
