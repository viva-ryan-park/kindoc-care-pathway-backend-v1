# 0006. 라우팅은 FastAPI 표준 `APIRouter` 로 한다

- 상태: 채택
- 날짜: 2026-10-30
- 관련: ADR 0002(결정 원칙), ADR 0005(예외 계층), `docs/conventions.md` §3, §6

## 배경

팀은 새 API 를 `BaseResource` 클래스(`handle_list` / `handle_get` / `handle_post` / `handle_put` / `handle_delete`)로 만들고,
`create_router()` 가 에러 처리·Swagger 메타·공통 에러 응답을 붙이는 방식을 쓴다. 엔드포인트마다 같은 코드를 반복하지 않으려는 좋은 의도다.

타입은 문제가 아니다. 베이스 클래스의 `handle_*(self, *args, **kwargs)` 는 타입이 없지만, 실제 리소스는 인자와 반환 타입을
모두 달고 `create_router()` 가 반환 타입을 `response_model` 로 쓴다. 베이스에 타입을 붙이면 mypy strict 도 통과한다.

문제는 이 구조로 표현할 수 없는 것이 있다는 점이다.

- **상태 코드를 정할 수 없다.** `HandlerMeta` 에는 `summary`, `tags`, `dependencies`, `deprecated` 만 있다.
  생성 201, 삭제 204(규약 §3)를 내지 못하고 모든 응답이 200 이다.
- **PATCH 가 없다.** 수정은 `handle_put` 하나뿐이라, 값이 있는 필드만 바꾸는 PATCH(규약 §3)를 만들 수 없다.
- **경로가 두 개로 정해져 있다.** `{prefix}` 와 `{prefix}/{pk}` 뿐이고 경로 하나에 클래스 하나다.
  같은 리소스의 조회가 여러 개면 클래스가 여러 개가 된다(예: 약국 목록·지도·지도 상세·상세가 `handle_list` 하나짜리 클래스 4개).
  모든 경로를 `main.py` 의 `routes` 목록 한 곳에 등록해, 목록이 250줄을 넘고 도메인 코드와 떨어져 있다.
- **FastAPI 공식 문서·예제와 모양이 다르다.** 새로 온 사람이 사내 추상화를 따로 배워야 한다.
  저장소 안에서도 `BaseResource` 와 레거시 `APIRouter` 가 섞여 있어 두 방식을 모두 알아야 한다.
- 에러 처리를 라우트마다 감싸는 대신 **전역 예외 핸들러**로 하면 같은 효과를 더 단순하게 얻는다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| `BaseResource` 유지 | 상태 코드, PATCH, 경로 구조를 규약 §3 대로 만들 수 없다 |
| `BaseResource` 에 `status_code`·`handle_patch`·경로 확장을 더해 개선 | 결국 `APIRouter` 의 데코레이터 인자를 하나씩 다시 만드는 셈이다. 추상화를 유지하는 비용이 남고 FastAPI 기본 방식과의 차이도 그대로다 |
| **표준 `APIRouter` + 전역 예외 핸들러 (채택)** | FastAPI 문서 그대로 쓰고, 공통 처리는 핸들러·응답 헬퍼(`ok()`)·규약으로 맞춘다 |

## 결정

- 도메인마다 `router.py` 에 `APIRouter` 를 만들고 데코레이터로 라우트를 정의한다.
- 모든 라우트에 `response_model`, `status_code`, `summary` 를 명시한다 (규약 §3).
- 에러 처리는 `core/exceptions.py` 의 전역 예외 핸들러가 한다 (ADR 0005). 라우트 안에서 `try/except` 하지 않는다.
- 성공 응답은 `ok(data)` 헬퍼로 `ApiResponse` 에 감싼다.

## 결과

**장점**

- 상태 코드(201, 204)와 PATCH 를 규약 §3 대로 쓴다.
- 경로는 도메인의 `router.py` 에 있고, `src/app/api.py` 에는 도메인마다 `include_router` 한 줄만 추가한다.
- FastAPI 공식 문서와 예제를 그대로 적용할 수 있어 새로 온 사람이 바로 읽는다.
- 동작형 엔드포인트(`POST /orders/{id}/cancellations`)도 같은 방식으로 만든다.

**영향**

- 라우트마다 데코레이터 인자(`response_model`, `summary` 등)를 직접 쓰므로 코드가 조금 길어진다. 빠뜨림은 리뷰와 규약으로 막는다.
- `BaseResource`·`create_router()` 에 익숙한 팀원은 방식이 바뀐다. 가이드의 "새 도메인 만들기"에서 예제로 설명한다.
- 배포·CI 영향 없음.
