# 0018. 테스트 DB 는 testcontainers 로 띄운다

- 상태: 채택
- 관련: `docs/conventions.md` §13

## 배경

팀은 테스트 DB 를 테스트 밖에서 준비한다. 로컬은 `pytest-docker-compose.yml` 과 `.pytest-env` 로 DB 를 먼저 띄우고,
CI 는 러너에 설치된 MySQL 을 켜서 DB 를 만든다. 동작은 하지만

- 테스트를 돌리기 전에 해야 할 준비가 로컬과 CI 에서 서로 다르다.
- CI 러너의 MySQL 버전은 러너 이미지가 정해, 운영 버전과 다를 수 있다.
- 처음 온 사람은 준비 단계를 몰라 테스트가 DB 연결 오류로 실패한다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| 현재 방식 유지 | 위 비용이 남는다 |
| SQLite 로 테스트 | 빠르지만 MySQL 과 동작이 달라(타입, 제약, 시간) 실제 버그를 놓친다 |
| **testcontainers (채택)** | 테스트가 시작될 때 MySQL 컨테이너를 직접 띄우고 끝나면 지운다 |

## 결정

- `tests/conftest.py` 의 세션 fixture 가 `testcontainers[mysql]` 로 MySQL 9.7 컨테이너를 띄우고, 마이그레이션을 적용한다.
- 테스트마다 데이터를 격리한다. 통합 테스트가 하나 끝날 때마다 모든 테이블을 비운다 (`tests/integration/conftest.py`).
- 로컬과 CI 모두 `make test` 하나로 실행한다.

## 결과

**장점**

- 준비 단계가 없다. Docker 만 켜져 있으면 `make test` 로 끝난다.
- 로컬과 CI 가 같은 방법·같은 MySQL 버전으로 테스트한다.
- 개발·운영 DB 에 테스트가 붙을 가능성이 구조적으로 없다.

**영향**

- 로컬에 Docker 가 필요하다 (팀은 이미 Docker 를 쓴다).
- 테스트 세션 시작마다 컨테이너 기동 시간(수 초~십수 초)이 든다.
- **CI**: MySQL 을 켜고 DB 를 만드는 단계가 빠진다. GitHub Actions 의 Ubuntu 러너는 Docker 를 기본 제공한다.
