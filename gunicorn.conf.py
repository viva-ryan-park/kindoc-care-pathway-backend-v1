"""컨테이너에서 서버를 띄우는 gunicorn 설정 (ADR 0019).

실행: gunicorn -c gunicorn.conf.py app.main:app   (docker/Dockerfile 의 CMD)
로컬 개발은 자동 재시작이 되는 `make run`(uvicorn --reload)을 쓴다.

값은 adoc-backend 운영 설정을 따른다.
워커 수·타임아웃은 배포 환경마다 다를 수 있어 환경 변수로 바꾼다.
이 파일은 앱 밖(gunicorn 프로세스)의 설정이라 Settings 대신 환경 변수를 직접 읽는다.
"""

import os

bind = "0.0.0.0:8000"
worker_class = "uvicorn_worker.UvicornWorker"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
# 요청 하나가 이 시간(초)을 넘기면 워커를 교체한다.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "300"))
# 앞단 로드밸런서의 유휴 타임아웃(흔히 60초)보다 길어야 한다.
# 짧으면 로드밸런서가 재사용하려던 연결을 서버가 먼저 끊어 502 가 난다.
keepalive = 65
backlog = 2048
worker_connections = 1000

# 앱을 마스터 프로세스에서 한 번 불러온 뒤 워커를 복제한다 (기동이 빠르고 메모리를 나눠 쓴다).
# DB 연결 풀은 lifespan 에서 워커마다 따로 연다.
preload_app = True

# 접근 로그는 앱의 RequestContextMiddleware 가 요청 ID 와 함께 남긴다.
# gunicorn 의 접근 로그는 끈다.
accesslog = None
# gunicorn 자체 로그는 표준 출력으로 낸다.
# 앱이 뜨면 loguru 로 넘어가 같은 형식이 된다 (core/logging.py).
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "INFO").lower()
proc_name = "kindoc-care-pathway-backend"

# gunicorn 25.1 부터 생긴 원격 관리 소켓(gunicornc)은 쓰지 않는다.
# 컨테이너 실행 환경이 컨테이너를 관리한다.
# 켜 두면 홈 폴더가 없는 실행 사용자에서 소켓을 만들지 못해 에러 로그가 남는다.
control_socket_disable = True
