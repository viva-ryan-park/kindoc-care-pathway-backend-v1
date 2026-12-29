---
paths:
  - "src/app/**/*.py"
---

# 구조와 레이어 (규약 §1, §2, ADR 0008)

## 위치

- 도메인 폴더 파일은 `router.py` `schemas.py` `service.py` `repository.py` `exceptions.py` `dependencies.py` 만. 이름을 바꾸지 않는다.
- 모델은 `db/models/<domain>.py` 에 두고 `db/models/__init__.py` 에 등록한다. DB 에 저장되거나 여러 레이어가 쓰는 enum(목록 조회 조건 포함)은 `enums/<domain>.py`.
- 공통 코드: 앱을 모르는 순수 함수 → `lib/<주제>.py`, 앱 공통 인프라 → `core/`, 외부 서비스 → `integrations/<서비스>/client.py`, 서버에서 실행하는 명령 → `commands/`.
  `utils.py`, `helpers.py`, `common/` 은 만들지 않는다. 한 도메인만 쓰면 그 도메인 `service.py` 의 `_` 함수로 둔다.

## 레이어

- router: 요청 스키마를 받아 service 를 부르고 `ok()` 로 감싼다. 판단, 쿼리, `try/except` 를 하지 않는다.
- service: 업무 규칙, 트랜잭션(`in_transaction(DEFAULT_CONNECTION)`), 도메인 예외. `HTTPException`·`Request` 를 쓰지 않는다.
- repository: Tortoise 쿼리만. 없으면 `None` 을 돌려준다.
- 의존성 주입은 `Annotated[X, Depends(get_x)]`. 타입 별칭(`XDep = Annotated[...]`)과 기본값 방식(`x: X = Depends()`)은 쓰지 않는다.

## 다른 도메인

- 동작·확인이 필요하면 그 도메인의 service 를 `dependencies.py` 로 주입받는다. 다른 도메인의 repository 는 import 하지 않는다.
- 예외: 로그인 확인은 router 에서 `auth/dependencies.py` 의 `get_current_account`·`get_current_admin`·`get_current_account_manager`(계정 관리 권한)·
  `get_current_account_before_password_change`(비밀번호를 바꾸기 전에도 써야 하는 API 만) 과 `auth/schemas.py` 의 `CurrentAccount` 를 바로 쓴다.
  `get_current_account` 는 2차 인증을 등록하지 않은 관리자도 막는다. 등록 API 만 `auth` 안에서 `get_current_account_before_totp_setup` 을 쓴다.
- 목록에 다른 테이블 값을 붙일 때는 내 repository 에서 조인(`select_related`)한다. 건마다 service 를 부르지 않는다 (N+1).

## 도구가 못 잡아 리뷰로 지키는 규칙 — 코드를 쓰거나 리뷰할 때 확인한다

1. **다른 도메인 테이블에 쓰지 않는다.** 생성·수정·삭제는 그 테이블의 소유 도메인 repository 만 한다 (읽기·조인은 허용).
2. **다른 도메인의 스키마를 내 요청·응답 스키마에 품거나 상속하지 않는다.** 필요한 필드만 가진 내 스키마를 만든다
   (예: `small_checkups/schemas.py` 의 `SmallCheckupMiddleSummary`). 다른 도메인 스키마는 그 service 반환값의 타입 힌트로만 쓴다.
3. **모델 쿼리(`Model.filter()`, `.create()`, `.get_or_none()` 등)는 repository 에서만** 부른다. service 는 모델을 타입으로만 쓴다.
4. ORM 모델을 응답으로 바로 내보내지 않는다. 항상 `XxxResponse` 로 바꾼다.
