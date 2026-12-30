# 새 도메인 만들기

있는 도메인을 복사해서 새 도메인을 만드는 순서다. 검진센터(`checkup_centers`)를 예로 들어, 이 도메인을 처음 만든다면
어떤 순서로 만드는지 따라간다. 새 도메인은 이름만 바꿔 같은 순서로 만든다.

- 기준 정보(목록·상세·등록·수정·삭제) → `checkup_centers/` 를 복사한다.
- 다른 도메인의 service 로 권한을 확인하고 테이블을 조인함 → `checkup_result_memos/` 를 복사한다.

## 0. 이름 정하기

| 대상 | 규칙 | 예 |
|---|---|---|
| 도메인 폴더, 모델 파일, enum 파일 | 복수형 snake_case, 셋 다 같은 이름 | `checkup_centers/`, `db/models/checkup_centers.py`, `enums/checkup_centers.py` |
| 테이블 | 복수형 snake_case, `Meta.table` 에 항상 적는다 | `checkup_centers` |
| URL | 복수형 kebab-case | `/api/v1/checkup-centers` |
| 클래스 | 단수형 PascalCase | `CheckupCenter`, `CheckupCenterService` |

파일 이름을 도메인 이름과 똑같이 맞추면, "센터 관련 파일"을 이름 하나로 모두 찾을 수 있다 (규약 §7).
이미 있는 테이블만 쓰는 도메인은 모델·enum 파일을 새로 만들지 않는다 (예: `checkup_result_memos/` 는 `db/models/checkup_results.py` 를 쓴다).

## 1. 모델 — `db/models/checkup_centers.py`

```python
class CheckupCenter(Model, BaseMixin):
    """검진센터 (병원 등록 기본정보)."""

    code = fields.CharField(max_length=50, unique=True, description="병원코드 (H 뒤에 숫자)")
    name_kor = fields.CharField(max_length=100, description="병원명")
    hospital_category: fields.ForeignKeyRelation[HospitalCategory] = fields.ForeignKeyField(
        "models.HospitalCategory",
        related_name="checkup_centers",
        on_delete=fields.RESTRICT,
        description="병원규모",
    )
    hospital_category_id: int
    ...

    class Meta:
        table = "checkup_centers"
```

- `BaseMixin` 이 `id`, `created_at`, `updated_at` 을 붙인다.
- 모든 필드에 `description` 을 단다. DB 컬럼 주석이 된다.
- 시각은 `DatetimeField`(UTC 저장), 날짜만 있으면 `DateField` (규약 §9).
- enum 을 저장하면 `enums/checkup_centers.py` 에 `StrEnum` 으로 만들고 `CharEnumField(..., max_length=20)` 로 저장한다.
  `max_length` 를 정하지 않으면 지금 가장 긴 값에 맞춰져, 값을 추가할 때 컬럼 변경이 필요해진다.

`db/models/__init__.py` 에 import 를 추가한다. 빠뜨리면 Tortoise 와 마이그레이션이 모델을 찾지 못한다.

```python
from app.db.models.checkup_centers import CenterGroup, CheckupCenter, HospitalCategory
```

## 2. 마이그레이션

```bash
make up
make makemigrations name=<이름>
uv run tortoise sqlmigrate models <번호>_<이름>   # 만들어질 SQL 미리 보기
make migrate
```

SQL 을 꼭 읽어 본다 — 컬럼 타입, null 여부, 인덱스, FK 동작(`ON DELETE`). 생성된 파일은 손으로 고치지 않는다.
틀렸으면 파일을 지우고 모델을 고쳐 다시 만든다 (아직 커밋 전일 때만).

**이미 있는 테이블에** 외래키 칸을 추가했으면 외래키 제약을 따로 건다. 자동으로 만든 마이그레이션에는 칸만 있고 제약이 없다
([ADR 0003](../decisions/0003-ORM과-마이그레이션.md)).

```bash
uv run tortoise makemigrations --empty -n <이름> models
```

빈 파일에 `RunSQL` 로 제약을 거는 SQL 과 되돌리는 SQL 을 쓴다. 제약과 함께 생긴 인덱스도 되돌릴 때 지운다.

```python
operations = [
    ops.RunSQL(
        "ALTER TABLE `<테이블>` ADD CONSTRAINT `fk_<테이블>_<칸>` "
        "FOREIGN KEY (`<칸>`) REFERENCES `<대상 테이블>` (`id`) ON DELETE RESTRICT",
        "ALTER TABLE `<테이블>` DROP FOREIGN KEY `fk_<테이블>_<칸>`, "
        "DROP INDEX `fk_<테이블>_<칸>`",
    ),
]
```

## 3. 도메인 폴더 — `checkup_centers/` 를 복사

```bash
cp -r src/app/checkup_centers src/app/<새 도메인>
```

파일 6개를 이 순서로 고친다. 안쪽(남이 의존하는 것)부터 고쳐야 import 오류가 적다.

| 순서 | 파일 | 고칠 것 |
|---|---|---|
| 1 | `exceptions.py` | `CheckupCenterNotFoundError` 등. `code` 와 `message` 를 고정 ([에러 처리](errors.md)) |
| 2 | `schemas.py` | `…CreateRequest`(RequestSchema 상속), `…UpdateRequest`, `…ListQuery`, `…Response`, 전달용 `…CreateData`. 모든 필드에 `Field(description=...)` |
| 3 | `repository.py` | 쿼리. 없으면 `None`. 목록은 `paginate()`, 응답에 다른 테이블 값이 들어가면 `select_related` |
| 4 | `service.py` | 규칙과 예외. 다른 도메인이 필요하면 그 도메인 service 를 생성자로 받는다. 감사 기록·열람 기록 (아래) |
| 5 | `dependencies.py` | `get_checkup_center_repository`, `get_checkup_center_service` |
| 6 | `router.py` | `APIRouter(prefix="/checkup-centers", tags=["센터"])`. 모든 라우트에 `response_model`, `status_code`, `summary`, 로그인 확인 (아래) |

필요 없는 파일은 지워도 된다 (예: 다른 도메인을 쓰지 않으면 `dependencies.py` 가 단순해진다). 파일 이름은 바꾸지 않는다.

다른 도메인이 필요할 때는 [레이어와 의존 방향](layers.md)의 표를 따른다 — 동작은 그 도메인 service 로,
목록에 붙일 값은 내 repository 의 조인으로, 응답에는 필요한 필드만 가진 내 스키마로.

### 로그인 확인

로그인 전에 부르는 API(로그인, 수검자 본인인증 등)와 AI 서버 콜백을 뺀 모든 API 는 `auth/dependencies.py` 의 의존성으로 로그인을 확인한다. 빠뜨려도 오류가 나지 않고 누구나 부를 수 있게 되므로 꼭 확인한다.

| 부를 수 있는 사람 | 의존성 |
|---|---|
| 로그인한 계정 | `get_current_account` |
| 관리자 | `get_current_admin` |
| 계정 관리 권한이 있는 관리자 | `get_current_account_manager` |

병원 담당자도 쓰는 API 는 service 에서 센터 범위까지 확인한다 (`CheckupCenterService.find_accessible_center_ids()`).

### 감사 기록과 열람 기록

- 등록·수정·삭제는 `AuditLogService.record()` 로 감사 기록을 **같은 트랜잭션**에 남긴다.
  `enums/audit_logs.py` 에 동작(`AuditAction`)과 대상(`AuditTargetType`)을 추가한다. 비밀번호·토큰·건강정보는 기록 값에 넣지 않는다.
- 수검자 정보를 보여 주거나 내려받는 API 는 `AccessLogService.record()` 로 열람 기록을 남긴다 (`enums/access_logs.py`).

## 4. 라우터 등록 — `api.py`

```python
from app.checkup_centers.router import router as checkup_centers_router

api_router.include_router(checkup_centers_router)
```

고정 경로(`/checkup-centers/accessible`)가 `/{centerId}` 같은 변수 경로와 겹치면 고정 경로를 먼저 등록한다.

`make run` 으로 띄우고 <http://localhost:8000/docs> 에서 직접 호출해 본다.

## 5. 테스트

`tests/*/checkup_centers/` 를 복사해서 고친다. 자세한 방법은 [테스트 작성](testing.md).

| 파일 | 내용 |
|---|---|
| `tests/factories/checkup_centers.py` | `create_checkup_center()`(DB 저장), `build_checkup_center()`(단위 테스트용 객체) |
| `tests/unit/checkup_centers/test_service.py` | 규칙과 예외. repository 는 mock |
| `tests/integration/checkup_centers/test_repository.py` | 쿼리, 조인, DB 제약 |
| `tests/integration/checkup_centers/test_router.py` | API 응답 전체, 로그인하지 않았을 때 401, 권한이 없을 때 403 |

## 6. 확인

```bash
make check
```

lint(import 방향 포함), 타입, 테스트(도메인 경계 포함, 커버리지 80%), 취약점 검사를 모두 통과해야 한다.

## 체크리스트

- [ ] 도메인 폴더·모델 파일·enum 파일 이름이 같다 (복수형 snake_case)
- [ ] 모델에 `Meta.table` 이 있고, 모든 필드에 `description` 이 있다
- [ ] `db/models/__init__.py` 에 모델을 추가했다
- [ ] 마이그레이션을 만들고 SQL 을 읽어 봤다. 있는 테이블에 외래키 칸을 추가했으면 제약을 따로 걸었다
- [ ] 요청 스키마는 `RequestSchema`, 응답 스키마는 `Schema` 를 상속한다. 모델을 응답으로 바로 내보내지 않는다
- [ ] 쿼리는 repository 에만 있다. 다른 도메인은 service 로만 쓴다
- [ ] 로그인이 필요한 API 에 모두 로그인 확인이 있고, 병원 담당자가 쓰면 센터 범위도 확인한다
- [ ] 등록·수정·삭제는 감사 기록을, 수검자 정보 조회는 열람 기록을 남긴다
- [ ] 예외는 도메인 `exceptions.py` 에 `code`·`message` 와 함께 있다. `HTTPException` 을 쓰지 않는다
- [ ] `api.py` 에 라우터를 등록했다
- [ ] 테스트 세 종류를 썼다
- [ ] `make check` 가 통과한다
- [ ] PR 체크리스트의 마이그레이션 항목을 채웠다 (실행할 사람과 순서)
