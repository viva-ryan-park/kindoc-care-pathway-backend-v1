# 0019. 서버는 gunicorn + Uvicorn worker 로 실행한다

- 상태: 채택
- 날짜: 2026-10-30
- 관련: ADR 0002(결정 원칙)

## 배경

팀은 컨테이너 안에서 gunicorn 이 Uvicorn worker 여러 개를 관리하는 방식으로 운영한다
(`gunicorn --preload -c gunicorn.conf.py main:app`, `worker_class = "uvicorn.workers.UvicornWorker"`).
ECS 에서 문제없이 운영되고 있다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| uvicorn 단독, 워커 1개 (확장은 ECS 태스크 수로) | 단순하지만 지금 운영 방식(태스크당 워커 여러 개)과 용량 계획이 바뀐다 |
| uvicorn `--workers` | uvicorn 도 프로세스 관리를 하지만, 팀이 쓰는 gunicorn 설정(타임아웃, preload)과 운영 경험을 버린다 |
| **gunicorn + Uvicorn worker 유지 (채택)** | 큰 문제가 없으므로 유지한다 |

## 결정

- 컨테이너 실행 명령: `gunicorn -c gunicorn.conf.py app.main:app`. `--preload` 는 설정 파일의 `preload_app = True` 로 옮겼다.
- `gunicorn.conf.py` 는 저장소 루트에 두고, 워커 수·타임아웃은 환경 변수로 바꿀 수 있게 한다.
- worker 클래스는 **`uvicorn_worker.UvicornWorker`**(`uvicorn-worker` 패키지)를 쓴다.
- 로컬 개발은 자동 재시작이 되는 `uvicorn --reload` 로 띄운다 (`make run`).

## 결과

**장점**

- 운영 중인 방식과 같아 배포·용량 설정을 그대로 쓴다.
- gunicorn 이 죽은 워커를 다시 띄우고, 타임아웃이 넘은 요청의 워커를 교체한다.

**영향**

- **worker import 경로가 바뀐다.** uvicorn 은 0.30 부터 내장 `uvicorn.workers` 모듈을 더 이상 권장하지 않고
  별도 패키지 `uvicorn-worker` 로 옮겼다. `worker_class = "uvicorn_worker.UvicornWorker"` 로 쓴다.
- gunicorn 의 로그도 loguru 로 넘겨 같은 형식으로 낸다 (ADR 0009).
- **배포**: 컨테이너 실행 방식이 같으므로 ECS 태스크 정의·헬스 체크 변경은 없다.
