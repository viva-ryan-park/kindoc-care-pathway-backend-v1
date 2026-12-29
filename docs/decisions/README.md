# 결정 기록 (ADR)

대안이 있었는데 하나를 고른 결정을 `NNNN-<제목>.md` 로 남긴다.
형식: 배경 → 고려한 대안 → 결정 → 결과(장점, 영향).
결정을 뒤집을 때는 기존 문서를 고치지 않고 새 ADR 을 쓰고, 기존 문서 상태를 "대체됨(NNNN)" 으로 바꾼다.

원칙: 쓰던 방식에 큰 문제가 없으면 유지한다. 문제가 있으면 장점과 영향을 적은 개선안을 만들어 정한다.
비어 있는 번호는 쓰지 않았거나 지운 기록이다. 새 기록은 마지막 번호 다음부터 붙인다.

## 목록

| 번호 | 제목 | 요지 | 상태 |
|---|---|---|---|
| [0003](0003-ORM과-마이그레이션.md) | ORM 과 마이그레이션 | Tortoise ORM 유지(1.x), 마이그레이션은 aerich 대신 1.x 내장 CLI | 채택 |
| [0005](0005-예외-계층.md) | 예외 계층 | `ApiError` 계층 유지, `code`·`ConflictError` 추가, 422 는 `BusinessRuleError` | 채택 |
| [0006](0006-라우팅-APIRouter.md) | 라우팅 | `BaseResource` 대신 표준 `APIRouter` + 전역 예외 핸들러 | 채택 |
| [0007](0007-DI-표기-Annotated.md) | DI 표기 | `Annotated` 를 시그니처에 바로 쓰고 별칭·기본값 방식 금지 | 채택 |
| [0008](0008-모듈-경계와-의존-방향.md) | 모듈 경계와 의존 방향 | 모델은 `db/models/`, enum 은 `enums/`, import 는 안쪽으로만, 다른 도메인 repository 금지 | 채택 |
| [0009](0009-로깅-loguru.md) | 로깅 | loguru 유지, `core/logging.py` 에서 JSON 출력·요청 ID·표준 logging 통합 | 채택 |
| [0017](0017-패키지-관리-uv.md) | 패키지 관리 | Pipenv 대신 uv, 의존성은 `pyproject.toml` | 채택 |
| [0018](0018-테스트-DB-testcontainers.md) | 테스트 DB | 미리 띄운 DB 대신 testcontainers, `make test` 하나로 | 채택 |
| [0019](0019-서버-실행-gunicorn.md) | 서버 실행 | gunicorn + Uvicorn worker 유지 (`uvicorn-worker` 패키지) | 채택 |
| [0020](0020-Python-버전.md) | Python 버전 | 3.14 (지원 기간이 가장 길고 핵심 의존성이 모두 지원) | 채택 |
| [0021](0021-JSON-키-camelCase.md) | JSON 키 camelCase | 밖은 camelCase, 안은 snake_case. 스키마 베이스의 별칭 자동 생성, snake_case 요청은 400 | 채택 |
| [0022](0022-AI-서버-콜백은-기존-모양.md) | AI 서버 콜백 | AI 서버와 주고받는 것은 기존 모양 그대로 (envelope·camelCase 예외) | 채택 |
| [0023](0023-알림톡-발송은-API-서버-안의-작업.md) | 알림톡 발송 | 발송일에 API 서버 안의 작업이 넣고 결과를 읽는다. 여러 서버가 함께 돌아도 한 번만 보낸다 | 채택 |
