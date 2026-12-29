# 테스트 작성

도메인마다 테스트 세 종류를 쓴다. 각각 **무엇을 확인하는지**가 다르다. 규칙 목록은 규약 §13,
테스트 DB 의 배경은 [ADR 0018](../decisions/0018-테스트-DB-testcontainers.md).

## 세 종류

| 파일 | 대상 | 확인하는 것 | DB | 속도 |
|---|---|---|---|---|
| `tests/unit/<domain>/test_service.py` | service | 업무 규칙, 예외 변환 | 없음 (repository 는 mock) | 매우 빠름 |
| `tests/integration/<domain>/test_repository.py` | repository | 쿼리(정렬·필터·조인·페이지), DB 제약이 실제로 내는 예외 | MySQL | 빠름 |
| `tests/integration/<domain>/test_router.py` | API 전체 | 상태 코드, 응답 모양, `error.code` | MySQL | 빠름 |

왜 세 가지인가:

- service 단위 테스트는 "DB 가 병원코드 중복이면 `IntegrityError` 를 낸다"를 **가정**한다. 그 가정이 맞는지는
  repository 테스트가 실제 MySQL 로 확인한다.
- repository 테스트는 쿼리만 본다. 레이어를 모두 지난 결과(응답 모양, 상태 코드)는 API 테스트가 본다.
- 하나가 실패하면 원인이 어느 레이어인지 바로 보인다.

공통 코드(`core/`, `lib/`) 테스트는 `tests/unit/core/`, `tests/unit/lib/` 에 있다.
도메인 사이 import 규칙은 `tests/architecture/` 가 검사한다 (직접 쓸 일은 없다).

## 실행

```bash
uv run pytest tests/unit                          # DB 없이, 15초 안팎
uv run pytest tests/integration/checkup_centers   # 한 도메인만
uv run pytest -k duplicated                       # 이름에 duplicated 가 들어간 테스트만
make test                                         # 전체 + 커버리지 80% 검사 (CI 와 같다)
```

통합 테스트는 Docker 가 켜져 있어야 한다. 처음 실행될 때 MySQL 9.7 컨테이너를 띄우고 **실제 마이그레이션 파일을
적용**한다. 개발·운영 DB 에는 절대 붙지 않는다. 테스트가 하나 끝날 때마다 모든 테이블을 비운다.
메시지허브(msg_hub)도 같은 테스트 DB 를 가리킨다. 우리 테이블이 아니라 마이그레이션이 없어 UMS_MSG 만
모델에서 바로 만든다. 실제 msg_hub 에는 붙지 않아 알림톡이 나가지 않는다.
알림톡 발송 작업은 테스트 앱에서 돌지 않는다. 실제 시계로 돌면 테스트가 넣은 예약을 건드리기 때문이다.
발송 규칙은 `EvaluationSendService` 와 `FollowUpSendService` 를 시각을 넘겨 직접 불러 확인한다.
월별 로그 테이블(UMS_LOG_YYYYMM)이 필요한 테스트는 `CREATE TABLE ... LIKE UMS_MSG` 로 만들고 끝나면 지운다.

## 이름

`test_<동작>_<조건>_<결과>` — 이름만 보고 무엇이 깨졌는지 알 수 있게 쓴다.

```
test_create_checkup_center_unknown_category_returns_404
test_find_checkup_centers_paged_filters_combine
test_list_checkup_centers_no_category_skips_category_lookup
```

본문은 준비 → 실행 → 확인 순서로, 빈 줄로 나눈다.

## 테스트 데이터 — `tests/factories/<domain>.py`

테스트 안에서 모델을 길게 만들지 않고 factory 함수를 쓴다. 필요한 값만 넘기고 나머지는 기본값을 쓴다.

```python
group = await create_center_group(group_name="KMI")   # DB 에 저장 (통합 테스트)
center = await create_checkup_center(group=group, is_operation=False)
```

| 함수 | 쓰는 곳 | 만드는 것 |
|---|---|---|
| `create_<entity>()` | 통합 테스트 | DB 에 저장한 모델. 병원코드처럼 겹치면 안 되는 값은 자동으로 다르게 붙인다 |
| `build_<entity>()` | 단위 테스트 | 저장하지 않은 모델이나 스키마 (`build_checkup_center`, `build_account`, `build_session_account`) |

관계 객체(`center.hospital_category`)까지 읽는 코드는 `mocker.Mock(spec=CheckupCenter, ...)` 로 대신한다.

## service 단위 테스트

repository 를 `create_autospec` 으로 바꿔 끼운다. 실제 repository 에 없는 메서드를 부르거나 인자가 틀리면 실패한다.

```python
@pytest.fixture
def repository(mocker: MockerFixture) -> AsyncMock:
    mock: AsyncMock = mocker.create_autospec(CheckupResultMemoRepository, instance=True)
    mock.find_dispatch.return_value = mocker.Mock(id=5, checkup_result=mocker.Mock(center_id=7))
    ...
    return mock


async def test_delete_memo_of_other_raises_denied(
    service: CheckupResultMemoService, repository: AsyncMock, mocker: MockerFixture
) -> None:
    repository.find_memo.return_value = mocker.Mock(account_id=2)

    with pytest.raises(MemoDeleteDeniedError):
        await service.delete_memo(10, 3, _ADMIN, _CLIENT)

    repository.delete_memo.assert_not_awaited()   # 규칙에 걸리면 지우지 않는다
```

- 다른 도메인의 service 도 mock 으로 바꾼다. 그 도메인의 규칙은 그 도메인 테스트가 본다.
- 단위 테스트에는 DB 연결이 없다. service 의 `in_transaction` 은 `nullcontext()` 로 바꿔 끼운다.
- "무엇을 저장했나"는 repository 에 넘긴 값(`assert_awaited_once_with`)으로 확인한다.

## repository 통합 테스트

`tests/integration/` 아래의 테스트는 DB 가 자동으로 준비된다. repository 를 직접 부른다.

```python
async def test_find_checkup_centers_paged_search_matches_name_or_tel() -> None:
    repository = CheckupCenterRepository()
    by_name = await create_checkup_center(name_kor="KMI 강남센터", tel="0211112222")
    await create_checkup_center(name_kor="부산센터", tel="0515556666")
    ...

    name_page = await repository.find_checkup_centers_paged(
        PageQuery.model_validate({"page": 1, "size": 20}), search="강남"
    )
    ...

    assert [center.id for center in name_page.items] == [by_name.id]
```

DB 제약은 실제로 예외가 나는지 본다: 병원코드 중복 → `IntegrityError`, 센터가 있는 병원대분류 삭제 → `IntegrityError`.

## API 통합 테스트

`client` fixture 로 HTTP 를 호출하고 응답 전체를 본다.

```python
async def test_create_checkup_center_existing_code_returns_409_and_saves_nothing(
    client: AsyncClient,
) -> None:
    headers = await _admin_headers(client)
    category = await create_hospital_category(name="종합병원")
    await create_checkup_center(code="H00012", hospital_category=category)
    center_count = await CheckupCenter.all().count()

    response = await client.post(_CENTERS_URL, json=_create_body(groupName="새 그룹"), headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CENTER_CODE_DUPLICATED"
    assert await CheckupCenter.all().count() == center_count   # 저장되지 않았다
```

- 성공은 `data` 의 값, 실패는 상태 코드와 `error.code` 를 본다. `message` 문구는 확인하지 않는다 — 문구를 다듬을 때 테스트가 깨진다.
- 시각은 `+09:00` 으로 나가는지 한 번은 확인한다.
- 로그인하지 않으면 401, 권한이 없으면 403 인지 확인한다.

함께 쓰는 도구:

| 도구 | 하는 일 |
|---|---|
| `tests/logins.py` 의 `post_login()` | 로그인 요청을 보낸다. 2차 인증을 등록한 계정이면 번호를 붙여 준다 |
| `tests/access_reasons.py` 의 `register_access_reason()` | 관리자가 수검자 상세를 열기 전에 필요한 열람 사유를 등록한다 |
| `innerpink` fixture | AI 서버 대신 요청을 받는다. 통합 테스트에 자동으로 적용되어 실제 AI 서버로 나가지 않는다 |
| `health_age_server` fixture | 건강나이를 주는 서버를 대신한다. 필요한 테스트만 인자로 받는다 |

## 테스트가 정말 버그를 잡는지

새 테스트를 쓰면, 확인하려는 코드를 잠깐 틀리게 바꿔서 테스트가 **실패하는지** 본다. 처음부터 통과만 하는 테스트는
아무것도 지키지 않을 수 있다. 확인한 뒤 코드를 되돌린다.
