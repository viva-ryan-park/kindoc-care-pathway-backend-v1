# 요청의 흐름

`POST /api/v1/checkup-centers`(센터 등록) 요청 하나가 서버에 들어와서 응답이 나갈 때까지 어떤 코드를 지나는지 따라간다.
이 흐름을 한 번 따라가 보면 폴더 구조(규약 §1)와 레이어(규약 §2)가 왜 그렇게 나뉘었는지 보인다.

```
요청 ──▶ RequestContextMiddleware   요청 ID, 접속 IP, 로그 문맥, 접근 로그, 처리 못 한 예외 → 500
          │
          ▼
        FastAPI 라우팅             경로에 맞는 함수를 찾는다
          │
          ▼
        dependencies               로그인·관리자 확인 (아니면 401·403), CheckupCenterService 조립
          │
          ▼
        요청 검증                  본문을 CheckupCenterCreateRequest 로 검증 (틀리면 400)
          │
          ▼
        router   ── ok() ──────────▶ ApiResponse 로 감싼다
          │
          ▼
        service                    업무 규칙: 병원카테고리가 있나? 병원코드가 겹치나?
          │  └─▶ 다른 도메인 service (AuditLogService: 감사 기록)
          ▼
        repository                 Tortoise 쿼리
          │
          ▼
        MySQL                      UTC 로 저장
```

예외가 나면 어느 단계에서든 위로 올라가, 예외 핸들러가 같은 모양의 에러 응답으로 바꾼다 (아래 "에러가 나면").

## 0. 앱이 뜰 때 — `main.py`

요청을 받기 전에 `create_app()` 이 앱을 조립한다. 이 함수는 **등록만** 한다.

```python
def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    app = FastAPI(..., lifespan=_lifespan)
    ...
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    ...
    app.include_router(health_router)
    app.include_router(api_router)
    return app
```

- 설정은 `get_settings()` 한 곳에서만 읽는다 (환경 변수와 `.env`). 다른 곳에서 `os.environ` 을 읽지 않는다.
- `lifespan` 이 서버가 뜰 때 DB 연결 풀을 열고, 내려갈 때 닫는다. 연결마다 DB 세션 시간대를 UTC 로 맞춘다.
- `lifespan` 은 `worker.py` 의 알림톡 발송 작업도 함께 켜고 끈다. 요청과 상관없이 10분마다 돈다 ([ADR 0023](../decisions/0023-알림톡-발송은-API-서버-안의-작업.md)).
- `api_router`(`api.py`)가 `/api/v1` 아래에 도메인 라우터를 모은다. 새 도메인은 여기에 한 줄 추가한다.

## 1. 미들웨어 — `core/middleware.py`

모든 요청이 가장 먼저 지나는 곳이다.

- **요청 ID**: `X-Request-ID` 헤더가 있고 형식이 맞으면 그대로 쓰고, 아니면 새로 만든다. 응답 헤더와 응답 본문의
  `meta.requestId` 에 같은 값이 들어간다. 고객 문의가 오면 이 값으로 로그를 찾는다.
- **로그 문맥**: 요청을 처리하는 동안 남기는 모든 로그에 `request_id`, `method`, `path` 가 자동으로 붙는다.
  코드에서는 `logger.info("memo_created", checkup_result_id=...)` 처럼 이벤트만 남기면 된다.
- **접속 IP**: 요청한 곳의 IP 를 정해 둔다. 감사 기록과 로그인 기록이 이 값을 쓴다.
- **접근 로그**: 요청이 끝나면 `http_request` 로그 한 줄(상태 코드, 걸린 시간)을 남긴다. 성공한 `/health` 는 남기지 않는다.
- **처리하지 못한 예외**: 어디서도 잡지 못한 예외는 여기서 잡아 500 응답으로 바꾼다.

## 2. 라우팅, 로그인 확인, 요청 검증

FastAPI 가 경로에 맞는 함수(`checkup_centers/router.py` 의 `create_checkup_center`)를 찾고, 함수 인자를 보고 필요한 값을 준비한다.

```python
async def create_checkup_center(
    request: CheckupCenterCreateRequest,
    current_account: Annotated[CurrentAccount, Depends(get_current_admin)],
    client: Annotated[ClientInfo, Depends(get_client_info)],
    service: Annotated[CheckupCenterService, Depends(get_checkup_center_service)],
) -> ApiResponse[CheckupCenterResponse]:
    return ok(await service.create_checkup_center(request, current_account, client))
```

- **로그인 확인이 먼저다.** `get_current_admin` 이 액세스 토큰을 확인한다. 토큰이 없거나 틀리면 401 `UNAUTHENTICATED`,
  병원 담당자면 403 `ADMIN_REQUIRED` 다. 본문이 틀려도 로그인하지 않았으면 401 이 나간다.
- 로그인한 계정이면 누구나 쓰는 API 는 `get_current_account`, 계정 관리 권한이 필요한 API 는 `get_current_account_manager` 를 쓴다.
- `CheckupCenterCreateRequest` 는 `RequestSchema` 를 상속해 정의하지 않은 필드가 오면 거절한다.
  병원코드에 `1234` 가 오면(`H` 뒤에 숫자여야 한다) 함수가 실행되기도 전에 400 `VALIDATION_ERROR` 가 나간다.
- 시각 필드(`KstDatetime`)가 있으면 이 단계에서 UTC 로 바뀐다. 안쪽 코드는 UTC 만 다룬다.

## 3. 의존성 주입 — `checkup_centers/dependencies.py`

`Depends(get_checkup_center_service)` 를 보고 FastAPI 가 service 를 만들어 넘긴다.

```python
def get_checkup_center_service(
    repository: Annotated[CheckupCenterRepository, Depends(get_checkup_center_repository)],
    audit_service: Annotated[AuditLogService, Depends(get_audit_log_service)],
) -> CheckupCenterService:
    return CheckupCenterService(repository, audit_service)
```

센터 service 는 감사 기록을 남겨야 해서 **감사 기록 도메인의 service** 를 주입받는다. 다른 도메인의 repository 는
쓰지 않는다 — 그 도메인의 규칙을 건너뛰게 되기 때문이다 ([레이어와 의존 방향](layers.md)).
테스트에서는 이 함수를 바꿔 끼워 가짜 객체를 넣을 수 있다.

## 4. router — 넘기고 감싸기만

router 는 판단하지 않는다. 요청을 service 에 넘기고, 결과를 `ok()` 로 감싼다.
`ok()` 가 공통 응답 모양(`ApiResponse`)과 `meta.requestId` 를 채운다.

## 5. service — 업무 규칙

```python
async def create_checkup_center(
    self, request: CheckupCenterCreateRequest, account: CurrentAccount, client: ClientInfo
) -> CheckupCenterResponse:
    actor = account_actor(account)
    try:
        async with in_transaction(DEFAULT_CONNECTION):
            hospital_category_id = await self._hospital_category_id(request.category)   # 없으면 404
            group_id = await self._group_id(...)
            if await self.repository.exists_checkup_center_code(request.code):
                raise CenterCodeDuplicatedError()
            data = CheckupCenterCreateData(...)
            center = await self.repository.create_checkup_center(data)
            await self._record(AuditAction.CENTER_CREATED, ...)
    except IntegrityError as error:
        raise CenterCodeDuplicatedError() from error
    return await self.get_checkup_center(center.id)
```

- "없는 병원카테고리면 404, 이미 있는 병원코드면 409" 같은 **판단은 service 에서만** 한다.
- 규칙에 어긋나면 응답을 직접 만들지 않고 **예외를 던진다**. 응답으로 바꾸는 일은 예외 핸들러가 한다.
- 센터 저장과 감사 기록은 한 트랜잭션이다. 감사 기록이 실패하면 센터도 저장되지 않는다.
- 결과는 모델 그대로가 아니라 응답 스키마(`CheckupCenterResponse`)로 바꿔 돌려준다. 컬럼을 추가해도 API 응답이 몰래 바뀌지 않는다.

## 6. repository — 쿼리

```python
async def create_checkup_center(self, data: CheckupCenterCreateData) -> CheckupCenter:
    return await CheckupCenter.create(code=data.code, name_kor=data.name_kor, ...)

async def get_checkup_center(self, center_id: int) -> CheckupCenter | None:
    return await CheckupCenter.get_or_none(id=center_id).select_related("hospital_category", "group")
```

- Tortoise 쿼리는 repository 에서만 쓴다. service 가 `CheckupCenter.filter()` 를 부르지 않는다.
- 응답에 병원카테고리와 병원대분류 이름이 들어가므로 `select_related` 로 함께 가져온다. 목록 조회도 JOIN 해서
  센터 수와 상관없이 쿼리 두 번(개수 세기, 조회)으로 끝낸다 ([N+1](glossary.md#n-plus-1)).

## 7. 응답이 나갈 때

```json
{
  "version": "KindocCarePathwayApi/1",
  "meta": {"requestId": "35aace8a…"},
  "success": true,
  "data": {
    "id": 1,
    "name": "KMI 강남",
    "code": "H00007",
    "category": "종합병원",
    "tel": "0212345678",
    "address": "서울 강남구 테헤란로 123, 5층",
    "isGroup": true,
    "groupName": "KMI",
    "isOperation": true,
    "accessScope": "CENTER"
  },
  "error": null
}
```

- 키 이름은 나갈 때 camelCase 가 된다. 코드 안에서는 `is_operation` 처럼 snake_case 다 (규약 §4).
- 시각이 있는 응답(메모의 `createdAt` 등)은 JSON 으로 나갈 때만 KST(`+09:00`, 초 단위)로 바뀐다. 날짜만 있는 값은 바꾸지 않는다.
- 미들웨어가 응답 헤더에 `X-Request-ID` 를 붙이고, 접근 로그를 남긴다.

## 에러가 나면

| 어디서 | 예 | 응답 |
|---|---|---|
| 로그인 확인 | 토큰이 없음, 병원 담당자가 부름 | 401 `UNAUTHENTICATED`, 403 `ADMIN_REQUIRED` |
| 요청 검증 | 병원코드 형식이 틀림 | 400 `VALIDATION_ERROR`, `details` 에 필드 위치 |
| service 가 던진 도메인 예외 | 없는 병원카테고리 | 404 `HOSPITAL_CATEGORY_NOT_FOUND` |
| DB 제약에 걸려 service 가 바꾼 예외 | 같은 병원코드가 동시에 등록됨 | 409 `CENTER_CODE_DUPLICATED` |
| 없는 경로, 지원하지 않는 메서드 | `DELETE /health` | 404 `NOT_FOUND`, 405 `METHOD_NOT_ALLOWED` |
| 처리하지 못한 예외 | 코드 버그 | 500 `INTERNAL_SERVER_ERROR`, 일반 문구만. ERROR 로그에 남기고 `requestId` 로 찾는다 |

모든 에러가 같은 `ApiResponse` 모양이다. 자세한 내용은 [에러 처리](errors.md).

## 더 읽기

- [레이어와 의존 방향](layers.md) — 왜 이렇게 나누는지
- [에러 처리](errors.md) — 예외를 어디서 어떻게 던지는지
- [새 도메인 만들기](new-domain.md) — 이 흐름을 내 도메인에 만들기
