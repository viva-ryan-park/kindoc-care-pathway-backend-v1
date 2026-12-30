# kindoc-care-pathway-backend

Kindoc Care Pathway 백엔드 API 다. 검진 결과를 등록하고, 종합소견과 유소견 판정을 관리하고,
추적관찰·유소견 보고서를 수검자에게 보낸다. 규칙과 설명서는 [`docs/`](docs/README.md) 에 있다.

## 필요한 것

| 도구 | 설치 | 쓰는 곳 |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) 0.13.13 | `brew install uv` | 파이썬 설치, 의존성 관리, 명령 실행. 파이썬 3.14 는 uv 가 알아서 설치한다 |
| Docker | Docker Desktop | 로컬 MySQL, 테스트 DB(testcontainers), 운영 이미지 빌드 |
| make | macOS 기본 포함 | 모든 개발 명령의 입구 |

## 처음 실행하기

```bash
make setup
```

의존성 설치, git 훅 설치, `.env` 생성을 한 번에 한다. `.env` 는 `.env.example` 을 복사한 로컬 전용 설정이고, 그대로 두어도 서버가 뜬다.
`TOTP_ENCRYPTION_KEY`(2차 인증 비밀값 암호화 키)는 `.env.example` 에 적힌 명령으로 새로 만들어 넣는다.

```bash
make up
```

로컬 MySQL 9.7 을 띄운다 (Docker). 준비될 때까지 기다린다.

```bash
make migrate
```

테이블을 만들고 검사항목, 유소견 판정 기준, 병원규모 같은 기초 데이터를 넣는다 (마이그레이션 적용).

```bash
make create-admin email=admin@example.com name=관리자
```

첫 관리자 계정을 만든다. 비밀번호는 입력 창에서 받는다. 관리자는 처음 로그인할 때 2차 인증을 등록한다.

```bash
make run
```

개발 서버를 띄운다. 코드를 고치면 자동으로 다시 시작한다.
API 문서: <http://localhost:8000/docs>, 헬스 체크: <http://localhost:8000/health>

### 로컬에서 함께 쓰는 것

`.env` 에서 켜고 끈다. 값의 뜻은 `.env.example` 에 있다.

| 기능 | 로컬에서는 |
|---|---|
| AI 유소견 판정 | AI 더미 서버(`inner-pink-dummy-server`)를 따로 띄우고 `INNERPINK_BASE_URL` 과 키를 맞춘다. 콜백을 받을 주소와 키는 더미 서버에 넣는다 |
| 부위별 건강나이 | `INNERPINK_RESULT_PAGE_BASE_URL` 을 비워 두면 받지 않는다 |
| 수검자 본인인증 | 포트원 키가 없으면 실패한다. 포트원 없이 확인하려면 `EXAMINEE_LOCAL_VERIFICATION_ENABLED=true` |
| 알림톡 발송 | `MSGHUB_DATABASE_URL` 을 비워 두면 발송 작업이 돌지 않고 예약만 남는다. **값을 넣으면 알림톡이 실제로 나갈 수 있다** |

## 자주 쓰는 명령

`make help` 로 전체 목록을 볼 수 있다.

| 명령 | 하는 일 |
|---|---|
| `make run` | 개발 서버 (자동 재시작) |
| `make up` / `make down` | 로컬 MySQL 시작 / 중지. 데이터까지 지우려면 `docker compose down -v` |
| `make makemigrations name=add_memos` | 모델을 바꾼 뒤 마이그레이션 파일 만들기 |
| `make migrate` | 마이그레이션 적용 |
| `make create-admin email=<이메일> name=<이름>` | 관리자 계정 만들기 |
| `make unlock-account email=<이메일>` | 계정 관리자의 비밀번호를 새로 넣고 로그인 잠금 풀기 |
| `make fmt` | 코드 서식 자동 수정 (Ruff) |
| `make check` | 커밋·PR 전 전체 검사: lint → 타입 → 테스트 → 취약점. CI 와 같다 |
| `make test` | 전체 테스트와 커버리지 (80% 미만이면 실패) |
| `make image` / `make up-app` | 운영 이미지 빌드 / 운영과 같은 이미지로 앱 띄우기 (<http://localhost:8001>) |

작업 중에는 테스트 일부만 빠르게 돌려도 된다. 커버리지 검사는 `make test` 에서만 한다.

```bash
uv run pytest tests/unit/checkup_centers
```

## 둘러보기

```
src/app/
  main.py, api.py      앱 조립, /api/v1 라우터 모음
  worker.py            API 서버 안에서 정해진 간격으로 도는 작업 (유소견·추적관찰 보고서 알림톡 발송)
  core/                도메인을 모르는 공통 코드 (설정, 로깅, 응답, 예외, 페이지네이션)
  db/                  Tortoise 설정, 모든 모델(db/models/)
  enums/  lib/         여러 레이어가 쓰는 enum, 앱을 모르는 순수 함수
  integrations/        외부 연동 (innerpink: AI 서버, msghub: 알림톡, portone: 본인인증)
  commands/            서버에서 사람이 실행하는 명령 (관리자 만들기, 잠금 풀기)
  health/              GET /health
  <domain>/            도메인 하나 = 폴더 하나 (router, schemas, service, repository, exceptions, dependencies)
                       예: checkup_centers/, checkup_results/, evaluations/, follow_up_reports/
tests/
  unit/                DB 없이 도는 테스트 (service, 공통 코드)
  integration/         실제 MySQL(testcontainers)로 도는 테스트 (repository, API)
  architecture/        도메인 사이 import 규칙
  factories/           테스트 데이터를 만드는 함수
migrations/            Tortoise 가 만든 마이그레이션. 손으로 고치지 않는다
docs/                  규약, 결정 기록, 설명서
```

처음이라면 [`docs/README.md`](docs/README.md) 의 "읽는 순서"를 따라간다.
요청 하나가 코드를 어떻게 지나가는지는 [요청의 흐름](docs/guide/request-flow.md)에 있다.

## 새 도메인 만들기

가까운 도메인의 모양을 따른다. 기준 정보는 `checkup_centers/`, 다른 도메인을 참조·조인하면 `checkup_result_memos/` 를 본다.
단계별 설명과 체크리스트는 [새 도메인 만들기](docs/guide/new-domain.md)에 있다.

## 커밋과 PR

- 커밋 메시지는 `[말머리] 제목` 형식이다. 말머리는 `[새기능]` `[버그수정]` `[기능개선]` `[기타]` — [규약 §14.2](docs/conventions.md#142-커밋-메시지).
  커밋할 때 훅이 서식·타입·오타·시크릿·말머리를 검사한다 (`make setup` 이 설치한다).
- PR 을 올리면 CI 가 `make check` 와 같은 검사와 이미지 빌드를 한다 (`.github/workflows/ci.yml`).
