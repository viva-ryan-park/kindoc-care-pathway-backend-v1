---
paths:
  - "tests/**"
---

# 테스트 (규약 §13, docs/guide/testing.md)

- 도메인마다 세 가지: `tests/unit/<domain>/test_service.py`(repository 는 `create_autospec` mock),
  `tests/integration/<domain>/test_repository.py`(실제 MySQL, 쿼리·제약), `tests/integration/<domain>/test_router.py`(HTTP, 응답 전체).
- 이름은 `test_<동작>_<조건>_<결과>`. 본문은 준비 → 실행 → 확인을 빈 줄로 나눈다.
- 테스트 데이터는 `tests/factories/<domain>.py` 의 함수로 만든다 (`create_*` DB 저장, `build_*` 저장 안 함).
- API 테스트는 상태 코드와 `error.code` 를 본다. `message` 문구는 확인하지 않는다.
- 개발·운영 DB 에 붙는 테스트를 만들지 않는다. 통합 테스트는 testcontainers 가 띄운 DB 만 쓴다.
- 새 테스트는 확인하려는 코드를 잠깐 틀리게 바꿔 실패하는지 본 뒤 되돌린다.
