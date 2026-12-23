# 0007. 의존성 주입은 `Annotated` 로 쓰고 별칭은 만들지 않는다

- 상태: 채택
- 관련: ADR 0002(결정 원칙), ADR 0006(라우팅), `docs/conventions.md` §6

## 배경

팀 규칙은 의존성 주입을 기본값 방식(`service: XService = Depends(get_x_service)`)으로만 쓰고,
`Annotated[X, Depends(...)]` 와 `XServiceDep` 같은 타입 별칭을 쓰지 않는 것이다.
이유는 "디버깅할 때 별칭을 따라가지 않고 시그니처에서 무엇이 주입되는지 바로 보여야 한다"이다.

실제 코드를 보면 다음과 같다.

- 규칙과 달리 `Annotated` 가 이미 널리 쓰인다. 테스트를 빼고 `Annotated[..., Depends(...)]` 가 약 260곳,
  기본값 방식이 약 630곳이다(2026-11 기준). 최근 `BaseResource` 리소스도 `Annotated` 로 쓴다(예: 약국 API).
- 규칙의 이유는 **별칭**에 대한 것이다. `Annotated[XService, Depends(get_x_service)]` 를 시그니처에 바로 쓰면
  주입 대상이 그대로 보인다. `Annotated` 자체를 금지할 이유는 적혀 있지 않다.
- 한 저장소에 두 방식이 섞여 있어, 새 코드를 쓸 때마다 어느 쪽을 따를지 정해야 한다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| 기본값 방식 유지 (`= Depends(...)`) | 함수를 FastAPI 밖에서 부르면 인자 자리에 `Depends` 객체가 들어가 타입이 맞지 않는다. FastAPI 공식 문서도 더는 이 방식을 권하지 않는다 |
| `Annotated` + 별칭 허용 (`XServiceDep`) | 시그니처가 짧아지지만, 무엇이 주입되는지 보려면 별칭 정의를 따라가야 한다. 팀 규칙이 막으려던 문제다 |
| **`Annotated` 를 시그니처에 바로 쓰고 별칭 금지 (채택)** | 팀 규칙의 이유(시그니처에서 바로 보인다)를 지키면서 FastAPI 공식 권장 방식을 따른다 |

## 결정

- 의존성은 `Annotated[X, Depends(get_x)]` 로 시그니처에 바로 쓴다. router 와 `dependencies.py` 모두 같다.
- `XDep = Annotated[...]` 같은 타입 별칭을 만들지 않는다.
- 기본값 방식(`x: X = Depends(...)`)은 쓰지 않는다.
- 쿼리 파라미터 묶음은 스키마로 받는다: `query: Annotated[XxxListQuery, Query()]` (ADR 0021).

## 결과

**장점**

- 함수를 FastAPI 밖(테스트, 다른 함수)에서 불러도 인자 타입이 맞아 mypy 가 검사한다.
- FastAPI 공식 문서·예제와 모양이 같다.
- 별칭이 없어 시그니처만 보고 주입 대상과 팩토리를 안다. 팀 규칙이 지키려던 점은 그대로다.

**영향**

- 기본값 방식에 익숙한 팀원은 표기가 바뀐다. 이미 저장소에 `Annotated` 코드가 많아 낯선 방식은 아니다.
- 시그니처가 조금 길어진다.
- 배포·CI 영향 없음.
