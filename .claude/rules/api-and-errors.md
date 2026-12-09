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

- 경로 `/api/v1/<복수형-kebab-case>`. 동사를 경로에 넣지 않는다. 생성·조회·수정·삭제가 아닌 동작은 결과를 리소스로 보고 POST.
- 목록 200, 단건 200, 생성 201, 수정 PATCH 200, 삭제 204(본문 없음).
- PATCH 는 값이 있는 필드만 바꾼다 (`request.model_dump(exclude_none=True)`).
- 모든 라우트에 `response_model`, `status_code`, `summary`. `tags` 는 라우터 단위.

## 응답 `[팀 계약]`

- 성공·실패 모두 `ApiResponse`. router 는 `ok(data)` 로 감싼다. `data` 안은 snake_case.
- 목록은 `PageResponse` (`{items, page_data}`). 페이지는 `core/pagination.py` 의 `PageParams`, `paginate()`, `to_page_response()`.

## 스키마 (Pydantic v2)

- 요청 본문은 `RequestSchema`(정의하지 않은 필드 거절), 그 밖은 `Schema` 상속. 모든 필드에 `Field(description=...)`.
- 금액은 `Decimal`(JSON 에서 문자열), `float` 금지. 시각은 `KstDatetime`(안에서는 UTC, JSON 은 KST). 날짜만 있으면 `date`.
- 이름: `XxxCreateRequest`, `XxxUpdateRequest`, `XxxListQuery`, `XxxResponse`, 전달용 `XxxCreateData`(frozen dataclass). `DTO` 접미어 금지.

## 에러

- service 가 도메인 예외를 던진다. 도메인 `exceptions.py` 에서 `core/exceptions.py` 계층을 상속하고 `code`(UPPER_SNAKE_CASE)·`message`(사용자에게 보일 한국어 문장)를 고정한다.
- 이름은 `<대상><상황>Error`. 없음 → `NotFoundError`, 중복·사용 중 → `ConflictError`, 규칙상 불가 → `BusinessRuleError`(422).
- 중복·참조 중 삭제는 DB 제약에 맡기고 `IntegrityError` 를 도메인 예외로 바꾼다 (`raise ... from error`).
- `HTTPException`, 숫자 에러 코드, router 의 `try/except` 를 쓰지 않는다.
