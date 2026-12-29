# 레이어와 의존 방향

코드를 하는 일에 따라 층([레이어](glossary.md#layer))으로 나누고, 호출과 import 는 한쪽 방향으로만 한다.
이 문서는 **왜** 그렇게 하는지를 설명한다. 규칙 목록은 규약 §2, 결정의 배경은 [ADR 0008](../decisions/0008-모듈-경계와-의존-방향.md).

## 왜 나누나 — 응집도는 높이고 결합도는 낮춘다

- **응집도**: 한 가지 일에 관한 코드가 한곳에 모여 있는 정도. 높을수록 "어디를 고치면 되나"가 분명하다.
- **결합도**: 한 코드를 고칠 때 다른 코드가 함께 영향을 받는 정도. 낮을수록 "생각지 못한 곳이 깨지는" 일이 줄어든다.

둘이 부딪히면 결합도를 우선한다. 응집도가 낮으면 번거로운 정도로 끝나지만, 결합도가 높으면 장애가 된다
([응집도와 결합도](glossary.md#cohesion-coupling)).

## 도메인 안의 레이어

```
router  →  service  →  repository  →  db.models
```

| 레이어 | 하는 일 | 하지 않는 일 |
|---|---|---|
| router | 요청 받기, service 호출, `ok()` 로 감싸기 | 판단, 쿼리, `try/except` |
| service | 업무 규칙, 트랜잭션, 도메인 예외 | HTTP(`HTTPException`, `Request`), 쿼리 직접 호출 |
| repository | Tortoise 쿼리 | 업무 판단, 예외로 "없음" 표현 |
| db.models | 테이블 정의 | 로직, 도메인 import |

나누면 좋은 점:

- **판단이 한곳에 모인다.** "병원 담당자는 어느 센터의 데이터를 볼 수 있나"는 `CheckupCenterService` 에만 있다.
  메모, 검진 결과 등 다른 도메인도 같은 service 를 부르므로 규칙을 건너뛸 수 없다.
- **쿼리가 한곳에 모인다.** 인덱스를 바꾸거나 N+1 을 고칠 때 repository 만 보면 된다.
- **테스트가 쉬워진다.** service 는 repository 를 가짜(mock)로 바꿔 DB 없이 규칙만 시험할 수 있다 ([테스트 작성](testing.md)).

### ❌ router 가 판단하고 쿼리한다

```python
@router.post("")
async def create_checkup_center(request: CheckupCenterCreateRequest) -> ApiResponse[CheckupCenterResponse]:
    category = await HospitalCategory.get_or_none(name=request.category)
    if category is None or await CheckupCenter.filter(code=request.code).exists():
        raise HTTPException(status_code=422, detail="입력값 확인")
    center = await CheckupCenter.create(code=request.code, hospital_category=category, ...)
    return ok(...)
```

- 규칙이 router 에 묻혀, 다른 진입점(서버 명령, 다른 API)에서는 같은 확인을 다시 써야 한다.
- 에러 응답 모양이 공통 응답(`ApiResponse`)과 다르고, 없는 병원카테고리(404)와 이미 있는 병원코드(409)를 구분하지 못한다.
- 감사 기록이 빠져도 알 수 없다.

### ✅ 지금 코드 (`checkup_centers/`)

```python
# router — 넘기고 감싸기만
return ok(await service.create_checkup_center(request, current_account, client))

# service — 규칙, 트랜잭션, 감사 기록
async with in_transaction(DEFAULT_CONNECTION):
    hospital_category_id = await self._hospital_category_id(request.category)   # 없으면 404
    ...
    if await self.repository.exists_checkup_center_code(request.code):
        raise CenterCodeDuplicatedError()
    center = await self.repository.create_checkup_center(data)
    await self._record(AuditAction.CENTER_CREATED, ...)

# repository — 쿼리만
return await CheckupCenter.create(code=data.code, name_kor=data.name_kor, ...)
```

## 패키지 사이의 방향 — 안쪽으로만

```
바깥   도메인 (checkup_centers/, checkup_results/, ...)
         │
중간   integrations/   db/models/   core/
         │
안쪽   enums/   lib/
```

import 는 바깥에서 안쪽으로만 한다. `core` 가 도메인을 import 하거나, `lib` 가 `core` 를 import 하면 안 된다.

- **잘 바뀌지 않는 쪽에 의존해야 안전하다.** `lib`, `enums`, `core` 는 거의 바뀌지 않는다. 모두가 여기에 의존해도
  파급이 작다. 반대로 `core` 가 도메인을 import 하면, 도메인 하나를 고칠 때 앱 전체가 영향을 받는다.
- **순환 import 가 생기지 않는다.** 방향이 하나면 원이 생길 수 없다. 파이썬의 순환 import 는 서버가 뜰 때에야
  터지고 원인을 찾기 어렵다 ([순환 import](glossary.md#circular-import)).

## 다른 도메인이 필요할 때

| 필요한 것 | 방법 | 예 |
|---|---|---|
| 다른 도메인의 **동작**·**확인** | 그 도메인의 service 를 주입받는다 (`dependencies.py`) | 메모 → `CheckupCenterService.find_accessible_center_ids()` |
| 목록에 다른 테이블 값을 붙이기 | 내 repository 에서 조인한다 (읽기만) | 메모 목록의 쓴 사람 이름 (`select_related("account")`) |
| 다른 도메인 테이블에 **쓰기** | 하지 않는다. 그 도메인 service 를 부른다 | 감사 기록 → `AuditLogService.record()` |
| 응답에 다른 도메인 정보 넣기 | 필요한 필드만 가진 **내 스키마**를 만든다 | 소분류 목록의 `SmallCheckupMiddleSummary {id, name}` |

다른 도메인의 repository 를 쓰지 않는 이유: 그 도메인의 service 에 있는 규칙(볼 수 있는 센터 확인, 감사 기록에 요청 ID 붙이기 등)을 건너뛴다.
다른 도메인의 응답 스키마를 품지 않는 이유: 그 API 에 필드가 추가되면 내 API 응답도 말없이 바뀐다.

반대로 **읽기·조인은 허용한다.** 메모 10건에 쓴 사람 이름을 붙이려고 계정 service 를 10번 부르면
쿼리가 10번 더 나간다 ([N+1](glossary.md#n-plus-1)). 테이블 쓰기는 소유 도메인만 하고, 읽기는 조인으로 한다
([테이블 소유 도메인](glossary.md#table-owner)).

## 도구가 지킨다

규칙을 외우지 않아도 어기면 검사가 실패한다.

| 규칙 | 도구 | 실패하는 곳 |
|---|---|---|
| 패키지 방향 (`lib`·`enums`·`core`·`db.models`·`integrations` 가 바깥을 import 하지 않음), router 가 repository·모델을 직접 import 하지 않음 | import-linter (`pyproject.toml`) | `make lint` |
| 다른 도메인은 dependencies·service 로만, 다른 도메인의 repository·router 금지 (router 가 `auth` 의 로그인 확인을 쓰는 것만 예외) | 아키텍처 테스트 (`tests/architecture/`) | `make test` |

예를 들어 `checkup_result_memos/service.py` 에 `from app.audit_logs.repository import ...` 를 쓰면 이렇게 실패한다.

```
다른 도메인은 dependencies·service 를 통해서만 쓴다 (router 의 auth 로그인 확인만 예외, 규약 §2):
app.checkup_result_memos.service → app.audit_logs.repository
```

도구로 못 잡는 것(모델 쿼리를 service 에서 부르기, 다른 도메인 테이블에 쓰기)은 리뷰로 지킨다.
