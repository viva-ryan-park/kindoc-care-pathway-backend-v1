# 0021. JSON 키는 camelCase 로 주고받는다

- 상태: 채택
- 관련: 규약 §3, §4, §5.2

## 배경

이 API 는 이 서비스의 화면(웹)이 쓴다. 화면은 JavaScript 라 camelCase 가 이름 규칙이고,
파이썬 코드와 DB 는 snake_case 가 이름 규칙이다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| snake_case 로 주고받기 | 바꿀 것이 없지만, 화면 코드에 snake_case 키가 섞인다 |
| 필드마다 `alias` 적기 | 모든 스키마의 모든 칸에 적어야 하고, 빠뜨리면 그 칸만 snake_case 로 나간다. 도구로 잡기 어렵다 |
| 응답 클래스에서 키 바꾸기 (`CamelResponse`) | 응답은 바뀌지만 들어오는 키, API 문서(Swagger), 검증 오류의 칸 위치를 바꾸는 코드를 따로 만들어야 한다 |
| **스키마 베이스에서 별칭 자동 생성 (채택)** | `Schema` 의 `alias_generator=to_camel` 한 줄로 응답·요청·쿼리·검증 오류 위치·문서가 함께 camelCase 가 된다. pydantic·FastAPI 기본 기능이다 |

## 결정

- 밖으로 나가고 들어오는 키(응답 envelope·`data`, 요청 본문, 쿼리·경로 파라미터 이름, 검증 오류 위치, API 문서)는 camelCase, 안(파이썬, DB)은 snake_case.
- `core/schemas.py` 의 `Schema` 가 camelCase 별칭을 자동으로 만든다. envelope(`ApiResponse` 등)도 `Schema` 를 상속한다.
- 요청 본문·쿼리 스키마(`RequestSchema`)는 camelCase 이름만 받는다. snake_case 나 정의하지 않은 이름은 400 `VALIDATION_ERROR`.
  잘못된 요청을 조용히 무시하지 않기 위해서다.
- 목록의 페이지 칸(`page`, `size`)은 목록 쿼리 스키마 안에 둔다(`PageQuery` 상속). 따로 받으면 쿼리 스키마가 페이지 칸을 모르는 이름으로 거절한다.
- 검증 오류 `details` 의 키는 약어 없이 `location`, `message`, `type` 으로 준다.
- 경로 파라미터는 `Path(alias=...)` 로 camelCase 이름을 준다.

## 결과

**장점**

- 화면 코드가 받은 키를 그대로 쓴다. 서버 코드는 snake_case 그대로다.
- 바꾸는 곳이 스키마 베이스 한 곳이라 칸을 빠뜨릴 일이 없다.

**영향**

- 코드 안에서 요청 스키마를 만들 때 `model_validate({...}, by_name=True)` 를 쓴다 (관리자 만들기 명령, 단위 테스트).
- 코드 안에서 스키마를 dict 로 바꿀 때 `model_dump(by_alias=False)` 를 준다. 주지 않으면 camelCase 키가 나온다.
- 스키마가 아닌 dict(에러 `details` 등)는 자동으로 바뀌지 않아 키를 camelCase 로 적는다.
- AI 서버와 주고받는 것은 이 규칙을 쓰지 않는다 (ADR 0022).
