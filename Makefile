# 모든 개발 명령의 입구. CI 도 같은 타깃을 부른다.
# 사용 가능한 타깃: make help

.DEFAULT_GOAL := help
.PHONY: help setup up up-app down run makemigrations migrate create-admin unlock-account image fmt lint typecheck test audit check

help: ## 타깃 목록
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  %-16s %s\n", $$1, $$2}'

setup: ## 의존성 설치, git 훅 설치, .env 생성
	uv sync
	@if [ -f .pre-commit-config.yaml ]; then \
		uv run pre-commit install --hook-type pre-commit --hook-type commit-msg; \
	fi
	@if [ ! -f .env ]; then cp .env.example .env && echo ".env 를 .env.example 에서 만들었습니다."; fi

up: ## 로컬 MySQL 시작 (준비될 때까지 기다린다)
	docker compose up -d --wait db

up-app: ## 운영과 같은 이미지(gunicorn)로 앱과 DB 를 띄운다 (http://localhost:8001)
	docker compose up -d --build --wait app

down: ## 로컬 컨테이너 중지 (데이터는 남는다. 지우려면 docker compose down -v)
	docker compose down

makemigrations: ## 모델 변경으로 마이그레이션 파일 생성 (예: make makemigrations name=add_items)
	uv run tortoise makemigrations $(if $(name),--name $(name))

migrate: ## 아직 적용하지 않은 마이그레이션을 DB 에 적용
	uv run tortoise migrate

create-admin: ## 첫 관리자 계정 만들기. 비밀번호는 입력 창에서 받는다 (예: make create-admin email=admin@kindoc.care name=홍길동)
	uv run python -m app.commands.create_admin --email "$(email)" --name "$(name)"

unlock-account: ## 계정 관리자 잠금 풀기. 새 비밀번호는 입력 창에서 받는다 (예: make unlock-account email=admin@kindoc.care)
	uv run python -m app.commands.unlock_account --email "$(email)"

run: ## 로컬 개발 서버 (코드 변경 시 자동 재시작)
	uv run uvicorn app.main:app --reload

image: ## 운영 이미지 빌드 (docker/Dockerfile)
	docker build -f docker/Dockerfile -t kindoc-care-pathway-backend .

fmt: ## 포맷과 자동 수정
	uv run ruff format .
	uv run ruff check --fix .

lint: ## 린트, 포맷, import 방향 검사 (수정하지 않음)
	uv run ruff check .
	uv run ruff format --check .
	uv run lint-imports

typecheck: ## 타입 검사
	uv run mypy

test: ## 전체 테스트와 커버리지 (80% 미만이면 실패)
	uv run pytest --cov

audit: ## 운영 의존성 취약점 검사
	@requirements=$$(mktemp); \
	uv export --frozen --no-dev --no-emit-project --format requirements-txt > $$requirements; \
	uv run pip-audit --disable-pip --require-hashes -r $$requirements; \
	status=$$?; rm -f $$requirements; exit $$status

check: lint typecheck test audit ## 커밋 전 전체 검사
