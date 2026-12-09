# 0009. 로깅은 loguru 를 유지하고 설정을 한곳에 모은다

- 상태: 채택
- 날짜: 2026-10-30
- 관련: ADR 0002(결정 원칙), `docs/conventions.md` §11

## 배경

팀은 loguru 를 쓰고 있다 (`from loguru import logger`). 라이브러리 자체에는 문제가 없다. 문제는 **설정이 없다**는 것이다.

- 기본 설정 그대로라 사람이 읽는 텍스트로만 나온다. 로그 수집기에서 필드로 검색·집계할 수 없다.
- 메시지를 f-string 으로 만들어(`f"[worker init] Tortoise init failed: {e}"`) 값이 문장에 섞인다.
- 요청 ID 가 로그에 자동으로 붙지 않아, 한 요청의 로그를 모아 보기 어렵다.
- uvicorn·gunicorn·Tortoise 는 표준 `logging` 을 쓰므로 loguru 로그와 형식이 다르게 따로 나온다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| structlog 로 교체 | JSON·컨텍스트 바인딩을 기본으로 지원하지만, 팀이 쓰던 API 가 바뀐다. 위 문제는 모두 loguru 설정으로 해결할 수 있으므로 바꾸지 않는다 |
| 표준 `logging` 만 사용 | 의존성은 없지만 구조화 로그를 만들기 번거롭다 |
| **loguru 유지 + 중앙 설정 (채택)** | 쓰는 법은 그대로 두고 `core/logging.py` 한 곳에서 출력·컨텍스트·통합을 설정한다 |

## 결정

`core/logging.py` 의 `configure_logging(settings)` 를 앱 시작 시 한 번 호출한다.

| 설정 | 내용 |
|---|---|
| 출력 형식 | `LOG_JSON=true`(배포 환경)면 **한 줄 JSON**, `false`(로컬)면 색이 있는 사람용 출력 |
| JSON 필드 | `timestamp`, `level`, `event`(메시지), `logger`, 그리고 `request_id` 와 호출 시 넘긴 키워드 값들을 최상위 필드로 |
| 요청 ID | 미들웨어가 `logger.contextualize(request_id=...)` 로 감싸, 그 요청 중 남긴 모든 로그에 자동으로 붙는다 |
| 표준 logging 통합 | uvicorn·gunicorn·Tortoise 의 표준 `logging` 출력을 loguru 로 넘겨(InterceptHandler) 같은 형식으로 낸다 |
| 예외 | `exc_info=True` 또는 `logger.exception()` 은 JSON 의 `exception` 필드에 스택을 담는다 |

쓰는 법 (규약 §11):

```python
from loguru import logger

logger.info("order_paid", order_id=order.id, amount=str(amount))
```

loguru 는 로그 함수에 넘긴 키워드 인자를 레코드의 `extra` 에 담는다. JSON 출력은 이 `extra` 를 필드로 펼친다.
메시지는 이벤트 이름만 쓰고, 값은 키워드 인자로 넘긴다.

## 결과

**장점**

- 팀이 쓰던 `logger.info(...)` 그대로다. 바뀌는 것은 "메시지에 값을 섞지 말고 키워드로 넘긴다"는 작성 규칙뿐이다.
- 배포 환경에서는 JSON 이라 로그 수집기에서 `order_id`, `request_id` 로 검색·집계할 수 있다.
- 모든 로그(앱, uvicorn, gunicorn, Tortoise)가 같은 형식·같은 요청 ID 로 나온다.

**영향**

- JSON 형식 변환 코드(sink)를 `core/logging.py` 에 직접 유지한다. structlog 였다면 라이브러리가 해 주는 부분이다.
- **배포**: 현재 FluentBit 설정은 컨테이너 로그의 `log` 필드를 이미 JSON 으로 파싱한다(`Parser json`, `Reserve_Data On`).
  JSON 한 줄로 출력하면 필드가 그대로 살아서 수집된다. 별도 변경은 필요 없다.
- **테스트**: pytest 의 `caplog` 은 loguru 로그를 잡지 못한다. 템플릿의 테스트 fixture 가 loguru sink 를 붙여 로그를 검사한다.
