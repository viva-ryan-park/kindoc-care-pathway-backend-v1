---
paths:
  - "src/app/db/**"
  - "src/app/**/repository.py"
  - "src/app/enums/**"
  - "migrations/**"
---

# DB·모델·시간 (규약 §1.4, §9)

- 모델은 `BaseMixin` 을 상속하고(`id` BigInt, `created_at`, `updated_at`) `Meta.table` 을 항상 적는다 (복수형 snake_case).
- 모든 필드에 `description`. FK 는 `fields.ForeignKeyRelation[...]` 타입을 단다. `on_delete` 를 의도에 맞게 고른다.
- enum 은 `StrEnum`, 값은 멤버 이름과 같은 `UPPER_SNAKE_CASE`, `Enum` 접미어 금지. DB 에는 `CharEnumField(..., max_length=20)`.
- 마이그레이션은 `make makemigrations name=...` 로 만든다. `migrations/` 파일은 손으로 고치지 않는다. 만든 뒤 `tortoise sqlmigrate` 로 SQL 을 확인한다.
- 있는 테이블에 외래키 칸을 추가하면 외래키 제약은 빈 마이그레이션의 `RunSQL` 로 따로 건다. 데이터 변환도 빈 마이그레이션에 쓴다 (ADR 0003).
- 시각은 UTC 로 저장하고 다룬다: `datetime.now(UTC)` 만. 인자 없는 `datetime.now()`, `utcnow()` 금지. 날짜만 있는 값은 `DateField` (검진일 `checkup_date` 만 예외, 규약 §9.1).
- "오늘", "이번 달" 조회는 `lib/timezones.py` 의 `kst_day_range()` 로 UTC 범위를 만들어 `__gte`/`__lt` 로 조회한다.
- repository 메서드 이름: `get_<entity>`·`find_<entity>`(한 건, 없으면 None), `find_<entities>`(여러 건), `find_<entities>_paged`, `exists_`, `count_`, `create_`, `update_`, `delete_`. 상태를 바꾸거나 여러 칸을 정해진 대로 바꾸면 그 동작 이름을 쓴다 (`cancel_send_schedule`, `reset_password`).
- 응답에 다른 테이블 값이 들어가면 `select_related` 로 조인한다 (N+1 방지).
