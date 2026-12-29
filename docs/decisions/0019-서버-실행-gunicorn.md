# 0019. 서버는 gunicorn + Uvicorn worker 로 실행한다

- 상태: 채택

## 배경

팀은 컨테이너 안에서 gunicorn 이 Uvicorn worker 여러 개를 관리하는 방식으로 운영한다
(`gunicorn --preload -c gunicorn.conf.py main:app`, `worker_class = "uvicorn.workers.UvicornWorker"`).
이 방식으로 문제없이 운영해 왔다.

## 고려한 대안

| 대안 | 판단 |
|---|---|
| uvicorn 단독, 워커 1개 (확장은 컨테이너 수로) | 단순하지만 컨테이너 하나에 워커를 여러 개 두던 운영 방식과 달라진다 |
| uvicorn `--workers` | uvicorn 도 프로세스 관리를 하지만, 팀이 쓰는 gunicorn 설정(타임아웃, preload)과 운영 경험을 버린다 |
| **gunicorn + Uvicorn worker 유지 (채택)** | 큰 문제가 없으므로 유지한다 |

## 결정

- 컨테이너 실행 명령: `gunicorn -c gunicorn.conf.py app.main:app`. `--preload` 는 설정 파일의 `preload_app = True` 로 옮겼다.
- `gunicorn.conf.py` 는 저장소 루트에 두고, 워커 수·타임아웃은 환경 변수로 바꿀 수 있게 한다.
- worker 클래스는 **`uvicorn_worker.UvicornWorker`**(`uvicorn-worker` 패키지)를 쓴다.
- 로컬 개발은 자동 재시작이 되는 `uvicorn --reload` 로 띄운다 (`make run`).

## 결과

**장점**

- 팀이 운영해 본 방식이라 설정(타임아웃, preload)과 경험을 그대로 쓴다.
- gunicorn 이 죽은 워커를 다시 띄우고, 타임아웃이 넘은 요청의 워커를 교체한다.

**영향**

- **worker import 경로가 바뀐다.** uvicorn 은 0.30 부터 내장 `uvicorn.workers` 모듈을 더 이상 권장하지 않고
  별도 패키지 `uvicorn-worker` 로 옮겼다. `worker_class = "uvicorn_worker.UvicornWorker"` 로 쓴다.
- gunicorn 의 로그도 loguru 로 넘겨 같은 형식으로 낸다 (ADR 0009).
