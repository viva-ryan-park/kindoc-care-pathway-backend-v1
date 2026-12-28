# 결정 기록 (ADR)

대안이 있었는데 하나를 고른 결정을 `NNNN-<제목>.md` 로 남긴다.
형식: 배경 → 고려한 대안 → 결정 → 결과(장점, 영향).
결정을 뒤집을 때는 기존 문서를 고치지 않고 새 ADR 을 쓰고, 기존 문서 상태를 "대체됨(NNNN)" 으로 바꾼다.

결정 원칙(지금 방식을 기준으로, 문제가 있는 것만 바꾼다)과 전체 결정 현황은 [0002](0002-템플릿의-목적과-결정-원칙.md) 에 있다.

## 목록

| 번호 | 제목 | 요지 | 상태 |
|---|---|---|---|
| 0001 | 결정 기록 방식 | `docs/decisions/` 에 ADR 로 남긴다 | 예정 |
| [0002](0002-템플릿의-목적과-결정-원칙.md) | 템플릿의 목적과 결정 원칙 | 팀 FastAPI 공통 규칙. 지금 방식에 큰 문제가 없으면 유지, 개선은 팀이 결정 | 채택 |
| [0003](0003-ORM과-마이그레이션.md) | ORM 과 마이그레이션 | Tortoise ORM 유지(1.x), 마이그레이션은 aerich 대신 1.x 내장 CLI | 채택 |
| 0004 | 응답 envelope | 공통 `ApiResponse`, 검증 실패 400, 키 이름은 ADR 0021 | 예정 |
| [0005](0005-예외-계층.md) | 예외 계층 | `ApiError` 계층 유지, `code`·`ConflictError` 추가, 422 는 `BusinessRuleError` | 채택 |
| [0006](0006-라우팅-APIRouter.md) | 라우팅 | `BaseResource` 대신 표준 `APIRouter` + 전역 예외 핸들러 | 채택 |
| [0007](0007-DI-표기-Annotated.md) | DI 표기 | `Annotated` 를 시그니처에 바로 쓰고 별칭·기본값 방식 금지 | 채택 |
| [0008](0008-모듈-경계와-의존-방향.md) | 모듈 경계와 의존 방향 | 모델은 `db/models/`, enum 은 `enums/`, import 는 안쪽으로만, 다른 도메인 repository 금지 | 채택 |
| [0009](0009-로깅-loguru.md) | 로깅 | loguru 유지, `core/logging.py` 에서 JSON 출력·요청 ID·표준 logging 통합 | 채택 |
| 0010 | 페이지네이션 | fastapi-pagination 유지, 응답은 `pageData`, 페이지 칸은 목록 쿼리 스키마(`PageQuery`)로 | 예정 |
| 0011 | 레이어 강제 | import-linter | 예정 |
| 0012 | mypy strict 와 Tortoise 타입 | Tortoise 타입 힌트 한계와 허용하는 예외 범위 (구현 후 작성) | 예정 |
| 0013 | 시간 | UTC 저장, KST 로 응답(ISO 8601 + 오프셋), 날짜는 `DATE`. 해외 센터가 생기면 현지 일정 방식 검토 | 예정 |
| 0014 | 커밋 메시지 형식 | `[새기능]`·`[기능개선]`·`[기타]` 말머리 — 목록 확정 후 작성 | 합의 필요 |
| 0015 | enum | `StrEnum` + `CharEnumField`, 같은 뜻은 한 번만 정의 | 예정 |
| 0016 | 폴더 구조 | 도메인 파일 세트 고정, 공통 코드는 `lib`/`core`/`integrations`, Dockerfile 은 `docker/` | 예정 |
| [0017](0017-패키지-관리-uv.md) | 패키지 관리 | Pipenv 대신 uv, 의존성은 `pyproject.toml` | 채택 |
| [0018](0018-테스트-DB-testcontainers.md) | 테스트 DB | 미리 띄운 DB 대신 testcontainers, `make test` 하나로 | 채택 |
| [0019](0019-서버-실행-gunicorn.md) | 서버 실행 | gunicorn + Uvicorn worker 유지 (`uvicorn-worker` 패키지) | 채택 |
| [0020](0020-Python-버전.md) | Python 버전 | 3.14 (지원 기간이 가장 길고 핵심 의존성이 모두 지원) | 채택 |
| [0021](0021-JSON-키-camelCase.md) | JSON 키 camelCase | 밖은 camelCase, 안은 snake_case. 스키마 베이스의 별칭 자동 생성, snake_case 요청은 400 | 채택 |
| [0022](0022-AI-서버-콜백은-기존-모양.md) | AI 서버 콜백 | AI 서버와 주고받는 것은 기존 모양 그대로 (envelope·camelCase 예외) | 채택 |
| [0023](0023-알림톡-발송은-API-서버-안의-작업.md) | 유소견 알림톡 발송 | 발송일에 API 서버 안의 작업이 넣고 결과를 읽는다. 여러 서버가 함께 돌아도 한 번만 보낸다 | 채택 |
