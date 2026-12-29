---
paths:
  - "src/app/**/*.py"
---

# 네이밍·로깅·설정 (규약 §7, §10~§12)

- 약어를 만들지 않는다 (`req`, `cnt`, `qs` 금지. 예외: `id`, `url`, `api`, `db`). 매직 넘버는 이름 있는 상수로.
- bool 은 `is_`/`has_`/`can_`, 시각은 `_at`, 날짜는 `_date`, 개수는 `_count`.
- 로그는 `from loguru import logger` 로 이벤트 이름(`<대상>_<과거분사>`)과 키워드 인자만: `logger.info("memo_created", checkup_result_id=checkup_result_id)`.
  f-string 메시지 금지, 개인정보·건강정보 금지(ID 만), `request_id` 는 직접 넣지 않는다.
- 설정은 `core/config.py` 의 `Settings` 에서만 읽는다. 새 설정은 `.env.example` 에도 추가한다. `os.environ` 을 직접 읽지 않는다.
- async 함수 안에서 블로킹 호출(동기 HTTP, `time.sleep`)을 하지 않는다.
