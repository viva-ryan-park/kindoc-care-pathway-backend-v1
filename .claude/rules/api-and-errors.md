---
paths:
  - "src/app/**/router.py"
  - "src/app/**/schemas.py"
  - "src/app/**/service.py"
  - "src/app/**/exceptions.py"
  - "src/app/core/**"
---

# API·응답·에러 (규약 §3~§5, §8)

## API

- 경로 `/api/v1/<복수형-kebab-case>`. 경로·쿼리 파라미터 이름은 camelCase (`Path(alias="centerId")`). 동사를 경로에 넣지 않는다. 생성·조회·수정·삭제가 아닌 동작은 결과를 리소스로 보고 POST. 있는 예외(로그인 동작, 예약 취소, 내려받기, 단수 이름, AI 콜백)는 규약 §3 표에 있고, 새 API 는 규칙을 따른다.
- 목록 200, 단건 200, 생성 201, 부분 수정 PATCH 200, 모든 칸을 받아 통째로 바꾸면 PUT 200, 삭제 204(본문 없음). 새 리소스를 만들지 않는 POST 는 200.
- PATCH 는 값이 있는 필드만 바꾼다 (`request.model_dump(by_alias=False, exclude_none=True)`). 코드 안의 dict 는 항상 `by_alias=False`.
- 모든 라우트에 `response_model`, `status_code`, `summary`. `tags` 는 라우터 단위.

## 응답 `[팀 계약]`

- 성공·실패 모두 `ApiResponse`. router 는 `ok(data)` 로 감싼다. 예외: 파일 내려받기, 204, AI 서버 콜백(ADR 0022).
- 키 이름: 밖(응답·요청 본문·쿼리·검증 오류 위치·Swagger)은 camelCase, 안은 snake_case. `Schema` 가 별칭을 자동으로 만든다. 필드마다 `alias` 를 적지 않는다.
- 요청 본문·쿼리는 `RequestSchema` 상속: snake_case·모르는 이름은 400. 코드 안에서 만들 때는 `model_validate({...}, by_name=True)`. 에러 `details` dict 키는 camelCase 로 적는다.
- 목록은 `PageResponse` (`{items, pageData}`). 목록 쿼리 스키마는 `core/pagination.py` 의 `PageQuery` 상속, `paginate()`, `to_page_response(page, XxxResponse.model_validate)`. 응답 칸 이름이 모델과 다르면 한 건을 바꾸는 함수를 넘긴다.

## 스키마 (Pydantic v2)

- 요청 본문·쿼리는 `RequestSchema`(정의하지 않은 필드 거절), 그 밖은 `Schema` 상속. 모든 필드에 `Field(description=...)`.
- 시각은 `KstDatetime`(안에서는 UTC, JSON 은 KST). 날짜만 있으면 `date`.
- 이름: `XxxCreateRequest`, `XxxUpdateRequest`, `XxxListQuery`, `XxxResponse`, 전달용 `XxxCreateData`(frozen dataclass). `DTO` 접미어 금지.

## 에러

- service 가 도메인 예외를 던진다. 도메인 `exceptions.py` 에서 `core/exceptions.py` 계층을 상속하고 `code`(UPPER_SNAKE_CASE)·`message`(사용자에게 보일 한국어 문장)를 고정한다.
- 이름은 `<대상><상황>Error`. 없음 → `NotFoundError`, 중복·사용 중 → `ConflictError`, 규칙상 불가 → `BusinessRuleError`(422).
- 중복·참조 중 삭제는 DB 제약에 맡기고 `IntegrityError` 를 도메인 예외로 바꾼다 (`raise ... from error`).
- `HTTPException`, 숫자 에러 코드, router 의 `try/except` 를 쓰지 않는다. 숫자 코드는 AI 서버 콜백만 예외다 (ADR 0022).
