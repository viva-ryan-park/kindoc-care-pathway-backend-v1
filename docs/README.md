# 문서 지도

이 저장소의 문서는 용도에 따라 세 종류로 나뉜다. 지금 하려는 일에 맞는 문서부터 읽는다.

| 문서 | 언제 읽나 | 성격 |
|---|---|---|
| [`guide/`](guide/) | 처음 왔을 때, 구조가 어떻게 돌아가는지 알고 싶을 때 | 설명서 — 순서대로 읽는다 |
| [`conventions.md`](conventions.md) | 코드를 쓰다가 "이건 어디에 두지? 이름은?"이 궁금할 때 | 규칙 사전 — 필요한 절만 찾아본다 |
| [`decisions/`](decisions/) | 규칙이 왜 이런지 궁금하거나, 바꾸고 싶을 때 | 결정 기록(ADR) — 배경과 대안까지 |

## 처음 왔다면 — 읽는 순서

1. 저장소 루트의 `README.md` — 로컬에서 띄우고 테스트 돌리기 (`make setup`, `make up`, `make migrate`, `make run`, `make check`)
2. [용어집](guide/glossary.md) — 훑어만 본다. 모르는 단어가 나올 때 다시 찾아온다
3. `guide/` 의 설명서 — 아래 표 순서대로 (특히 [요청의 흐름](guide/request-flow.md))
4. [규약](conventions.md) 의 §1 폴더 구조, §2 레이어 — 이 두 절이 나머지 규칙의 바탕이다
5. [ADR 0008 모듈 경계와 의존 방향](decisions/0008-모듈-경계와-의존-방향.md) — §1, §2 규칙이 왜 이런지

## 설명서 (`guide/`)

| 문서 | 내용 |
|---|---|
| [용어집](guide/glossary.md) | 문서와 리뷰에 나오는 용어 |
| [요청의 흐름](guide/request-flow.md) | 요청 하나가 미들웨어 → router → service → repository → DB → 응답으로 흐르는 길 |
| [레이어와 의존 방향](guide/layers.md) | 왜 나누는지, 응집도·결합도, 다른 도메인이 필요할 때, ❌/✅ 비교 |
| [에러 처리](guide/errors.md) | 예외를 어디서 던지고 응답이 어떤 모양이 되는지 |
| [새 도메인 만들기](guide/new-domain.md) | 도메인을 만드는 순서와 체크리스트 |
| [테스트 작성](guide/testing.md) | 테스트 세 종류를 언제 쓰는지, factory 쓰는 법 |
| [추적관찰 보고서 알림톡 발송](guide/follow-up-report-send.md) | 유소견 알림톡과 다른 점, 배포 전에 확인할 것 |
| [유소견 AI 자동 재시도](guide/evaluation-ai-retry.md) | 다시 보내는 규칙, 켜고 끄는 순서 |
| [센터 처음 데이터 넣기](guide/center-data-import.md) | 개발·QA·운영 DB 에 센터 데이터를 처음 한 번 넣는 순서 |
| [보안 준수 기준](guide/security-baseline.md) | 이 서비스가 지키는 보안 기준과 식약처 요구사항 35개를 구현한 곳. 설계 문서의 바탕 |

설명서는 이 저장소의 코드를 인용한다. 코드를 바꾸면 인용한 설명서도 함께 고친다.

## 이럴 때는 여기

| 상황 | 볼 곳 |
|---|---|
| 새 도메인을 만든다 | [새 도메인 만들기](guide/new-domain.md) |
| 새 API 를 만든다 | 규약 §3 API 설계, §4 응답 형식, §6 의존성 주입 |
| 에러를 어떻게 던질지 모르겠다 | 규약 §5 에러 |
| 공통 함수를 어디에 둘지 모르겠다 | 규약 §1.3 공통 코드 |
| enum 이나 상수를 추가한다 | 규약 §1.4 |
| 테이블·컬럼을 추가한다 | 규약 §9 DB · 모델, §9.1 시간 |
| 다른 도메인의 데이터가 필요하다 | 규약 §2 레이어 (예시 2, 3), ADR 0008 |
| 이름을 어떻게 지을지 모르겠다 | 규약 §7 네이밍 |
| 로그를 남긴다 | 규약 §11 로깅 |
| `make lint`·`make test` 가 import 규칙 위반으로 실패했다 | [레이어와 의존 방향](guide/layers.md) 의 "도구가 지킨다", ADR 0008 의 결정 1 (패키지별 import 표) |
| 보안 요구사항·인허가 자료를 확인한다 | [보안 준수 기준](guide/security-baseline.md) |
| 환경마다 센터 데이터를 처음 넣는다 | [센터 처음 데이터 넣기](guide/center-data-import.md) |
| 테스트를 쓴다 | [테스트 작성](guide/testing.md), 규약 §13 |
| 규칙을 바꾸고 싶다 | [`decisions/README.md`](decisions/README.md) 의 작성 방식대로 새 ADR 을 쓴다 |

## 문서를 고칠 때

- 규칙이 바뀌면 `conventions.md` 와 관련 ADR 을 **같은 PR** 에서 고친다.
- 새 용어를 문서에 처음 쓰면 [용어집](guide/glossary.md)에 추가하고 링크한다.
- 설명서의 코드 예시는 실제 코드에서 가져온다. 코드를 바꾸면 인용한 설명서도 확인한다.
