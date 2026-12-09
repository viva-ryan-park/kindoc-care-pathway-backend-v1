# syntax=docker/dockerfile:1
# 빌드: docker build -f docker/Dockerfile -t kindoc-care-pathway-backend .   (make image)
# 빌드 컨텍스트는 저장소 루트다. 들어가는 파일은 .dockerignore 가 정한다.

# 1단계: uv 로 의존성과 앱을 가상환경(/app/.venv)에 설치한다.
FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.14.10-slim AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# 의존성만 먼저 설치한다. 코드만 바뀌면 이 층은 캐시를 그대로 쓴다.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# --no-editable: 앱을 가상환경 안에 설치해, 실행 단계에 src 폴더가 없어도 된다.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# 2단계: 실행에 필요한 것만 담는다 (uv, 빌드 캐시, 소스는 넣지 않는다).
FROM python:3.14.10-slim AS runtime

# root 가 아닌 사용자로 실행한다. 앱이 뚫려도 컨테이너 안에서 할 수 있는 일이 줄어든다.
RUN groupadd --system app && useradd --system --gid app --no-create-home app

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY gunicorn.conf.py ./
# 마이그레이션은 사람이 실행한다 (ADR 0003). 같은 이미지로 일회성 컨테이너를 띄워 실행할 수 있게 넣는다:
#   docker run --rm -e DATABASE_URL=... <이미지> tortoise migrate
# tortoise CLI 는 현재 폴더의 pyproject.toml([tool.tortoise])에서 설정 위치를 읽는다.
COPY pyproject.toml ./
COPY migrations ./migrations

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER app
EXPOSE 8000
CMD ["gunicorn", "-c", "gunicorn.conf.py", "app.main:app"]
