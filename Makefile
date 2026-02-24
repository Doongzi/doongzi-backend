# [가짜 타겟 선언]
# 폴더에 동명의 파일이 생겨도 명령어(make test)가 실행되도록 보장
.PHONY: install run test lint up-local up-dev up-prod down clean logs

# 파일 경로 변수
COMPOSE_DIR   := deploy
COMPOSE_BASE  := -f $(COMPOSE_DIR)/docker-compose.yml
COMPOSE_LOCAL := -f $(COMPOSE_DIR)/docker-compose.local.yml
COMPOSE_CLOUD := -f $(COMPOSE_DIR)/docker-compose.cloud.yml

# ---------------------------------------------
# 1. 로컬 환경 (Python native) - Docker 안 쓸 때
# ---------------------------------------------
# 의존성 설치 (개발용 포함)
install:
	uv sync

# 테스트 및 린트 (로컬)
test:
	uv run pytest
lint:
	uv run ruff check . --fix
	uv run ruff format .

# ---------------------------------------------
# 2. Docker 환경 (Docker Compose)
# ---------------------------------------------
# 로컬 개발 (DB/Redis 컨테이너 + S3)
up:
	docker compose --env-file .env.local $(COMPOSE_BASE) $(COMPOSE_LOCAL) up -d --build

# dev 서버 배포 (RDS + ElastiCache + S3)
up-dev:
	docker compose --env-file .env.dev $(COMPOSE_BASE) $(COMPOSE_CLOUD) up -d --build

# prod 서버 배포 (RDS + ElastiCache + S3)
up-prod:
	docker compose --env-file .env.prod $(COMPOSE_BASE) $(COMPOSE_CLOUD) up -d --build

# 종료
down:
	docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) down

# 청소 (컨테이너, 볼륨, 이미지 찌꺼기 제거)
# 개발하다가 DB 꼬였을 때 'make clean' 하면 초기화됨!
clean:
	docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) down -v
	docker system prune -f

logs:
	docker compose --env-file .env.local $(COMPOSE_BASE) $(COMPOSE_LOCAL) logs -f
