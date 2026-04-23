# [가짜 타겟 선언]
# 폴더에 동명의 파일이 생겨도 명령어(make test)가 실행되도록 보장
.PHONY: install test lint up down clean logs revision migrate rollback health seed

# ※ 이 Makefile은 로컬 개발 전용 (Windows + WSL2 docker compose).
#   EC2(ubuntu) 배포 환경에서는 make를 쓰지 않고 docker compose 명령을 직접 사용한다.

# 파일 경로 변수
COMPOSE_DIR   := deploy
COMPOSE_BASE  := -f $(COMPOSE_DIR)/docker-compose.yml
COMPOSE_LOCAL := -f $(COMPOSE_DIR)/docker-compose.local.yml
ENV_FILE      := --env-file .env.local

# 마이그레이션 메시지 기본값 설정 (입력 누락 방지)
m ?= "update_schema"

# ---------------------------------------------
# 1. 로컬 환경 (Python native) - Docker 안 쓸 때
# ---------------------------------------------
# 의존성 설치 (개발용 포함)
install:
	uv sync

# 린트
lint:
	uv run ruff check . --fix
	uv run ruff format .

# ---------------------------------------------
# 2. Docker 환경 (Docker Compose)
# ---------------------------------------------
# 로컬 개발 (DB/Redis 컨테이너 + S3)
up:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) up -d --build

# 종료
down:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) down

# 테스트
test:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app pytest tests/

# OCR 작업 테스트 발행 (Redis 큐 직접 발행 + OcrTask PENDING 생성)
dispatch-ocr-task:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app uv run python -m tests.scripts.dispatch_ocr_task

# 등기부등본 LLM 분석 테스트 (fixture ocr_text 주입 + 서비스 직접 호출)
test-llm-registry:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app uv run python -m tests.scripts.test_llm_registry

# 더미 데이터 주입
seed:
	MSYS_NO_PATHCONV=1 docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app sh -lc 'cd /app && uv run python -m scripts.seed'

# S3 버킷 CORS 설정 (.env.local의 S3_BUCKET_NAME·ALL_CORS_ORIGINS 사용)
setup-s3-cors:
	MSYS_NO_PATHCONV=1 docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app sh -lc 'cd /app && uv run python -m scripts.setup_s3_cors'
# [EC2 ubuntu 배포 환경에서 실행 시]
#   docker compose --env-file .env.prod -f deploy/docker-compose.yml exec app \
#       uv run python -m scripts.setup_s3_cors
#   - local overlay(docker-compose.local.yml) 제외, .env.prod의 S3_BUCKET_NAME·ALL_CORS_ORIGINS 사용
#   - MSYS_NO_PATHCONV는 Git Bash 경로 변환 방지용이라 ubuntu에서는 불필요

# 청소 (컨테이너, 볼륨, 이미지 찌꺼기 제거)
# 개발하다가 DB 꼬였을 때 'make clean' 하면 초기화됨!
clean:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) down -v
	docker system prune -f

logs:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) logs -f


# ---------------------------------------------
# 3. 데이터베이스 마이그레이션 (Alembic)
# ---------------------------------------------
# 마이그레이션 스크립트 자동 생성
# 사용법: make revision m="add_user_table"
revision:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app alembic revision --autogenerate -m "$(m)"

# 최신 마이그레이션 DB에 반영
migrate:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app alembic upgrade head

# 가장 최근 마이그레이션 1단계 롤백 (실수했을 때 복구용)
rollback:
	docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app alembic downgrade -1


# ---------------------------------------------
# 4. 컨테이너 헬스체크 (상태 진단)
# ---------------------------------------------
# DB와 Redis가 정상적으로 명령을 받는지 확인
health:
	@echo "=== Redis healthcheck ==="; \
	REDIS=$$(docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec redis redis-cli ping 2>&1); \
	echo "$$REDIS"; \
	echo "=== PostgreSQL healthcheck ==="; \
	PG=$$(docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec db pg_isready -U doongzi 2>&1); \
	echo "$$PG"; \
	echo "=== Container status ==="; \
	PS=$$(docker compose $(ENV_FILE) $(COMPOSE_BASE) $(COMPOSE_LOCAL) ps 2>&1); \
	if ! echo "$$PS" | grep -qE "unhealthy|restarting|exited|dead"; then \
		echo "All containers running."; \
	else \
		echo "Some containers unhealthy."; \
	fi; \
	echo ""; \
	if echo "$$REDIS" | grep -q "PONG" \
		&& echo "$$PG" | grep -q "accepting connections" \
		&& ! echo "$$PS" | grep -qE "unhealthy|restarting|exited|dead"; then \
		echo "===== [ OK ] 모든 헬스체크 통과 ====="; \
	else \
		echo "===== [FAIL] 일부 헬스체크 실패 ====="; exit 1; \
	fi
