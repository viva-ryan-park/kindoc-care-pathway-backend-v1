# kindoc-care-pathway-backend

Kindoc Care Pathway 백엔드 API. Python 3.14, FastAPI, Tortoise ORM(MySQL 9.7), uv.

## 기준 문서

- 규칙의 기준은 `docs/conventions.md` 다. 판단이 필요하면 그 절을 읽고 따른다. 이유는 `docs/decisions/` (ADR).
- 코드를 쓰기 전에 `src/app/checkup_centers/`(기준 정보), `src/app/checkup_result_memos/`(조인·다른 도메인 사용)의
  모양을 따른다. 새 도메인은 `docs/guide/new-domain.md` 순서대로 만든다.
- 주제별 요약 규칙은 `.claude/rules/` 에 있다.

## 명령

| 할 일 | 명령 |
|---|---|
| 개발 서버 | `make run` (먼저 `make up` 으로 로컬 MySQL) |
| 마이그레이션 생성 / 적용 | `make makemigrations name=<이름>` / `make migrate` |
| 관리자 계정 만들기 / 계정 관리자 잠금 풀기 | `make create-admin email=<이메일> name=<이름>` / `make unlock-account email=<이메일>` (비밀번호를 입력 창에서 받으므로 사람이 실행한다) |
| 서식 자동 수정 | `make fmt` |
| 일부 테스트 | `uv run pytest tests/unit/<domain>` (DB 없음), `uv run pytest tests/integration/<domain>` (Docker 필요) |
| 작업을 마칠 때 | `make check` — lint(import 방향 포함) → mypy → 전체 테스트(커버리지 80%) → 취약점 |

## 하지 않는 것

- `migrations/` 의 파일을 손으로 고치지 않는다. 모델을 고치고 `make makemigrations` 로 만든다.
  데이터 변환과 외래키 제약만 빈 마이그레이션을 만들어 쓴다 (ADR 0003).
- `.env`, `.env.*`(`.env.example` 제외), 키 파일(`*.json` 자격 증명)을 읽거나 커밋하지 않는다.
- 개발·QA·운영 DB 에 연결하지 않는다. 로컬 MySQL(`make up`)과 테스트 컨테이너만 쓴다.
- 검사를 끄거나 우회하지 않는다 (`# noqa`, `# type: ignore`, 커버리지 기준, import-linter 계약 수정). 꼭 필요하면 이유를 주석으로 남기고 사람에게 알린다.

## 커밋 메시지

`[말머리] 제목` — 말머리는 `[새기능]` `[버그수정]` `[기능개선]` `[기타]` 중 하나 (규약 §14.2). commit-msg 훅이 검사한다.

## 문서

- 문서는 한국어 평서체("~한다")로 쓴다. 규칙에는 이유를 함께 쓴다.
- 규칙을 바꾸면 `docs/conventions.md` 와 관련 ADR 을 같은 변경에서 고친다.
- 코드를 바꾸면 그 코드를 인용한 `docs/guide/` 설명서도 확인한다.
