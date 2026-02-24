# [가짜 타겟 선언]
# 폴더에 동명의 파일이 생겨도 명령어(make test)가 실행되도록 보장
.PHONY: install run test lint up up-dev up-prod down clean logs revision migrate rollback

# 파일 경로 변수
COMPOSE_DIR   := deploy
COMPOSE_BASE  := -f $(COMPOSE_DIR)/docker-compose.yml
COMPOSE_LOCAL := -f $(COMPOSE_DIR)/docker-compose.local.yml
COMPOSE_CLOUD := -f $(COMPOSE_DIR)/docker-compose.cloud.yml

# 마이그레이션 메시지 기본값 설정 (입력 누락 방지)
m ?= "update_schema"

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


# ---------------------------------------------
# 3. 데이터베이스 마이그레이션 (Alembic)
# ---------------------------------------------
# 마이그레이션 스크립트 자동 생성
# 사용법: make revision m="add_user_table"
revision:
	docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app alembic revision --autogenerate -m "$(m)"

# 최신 마이그레이션 DB에 반영
migrate:
	docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app alembic upgrade head

# 가장 최근 마이그레이션 1단계 롤백 (실수했을 때 복구용)
rollback:
	docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec app alembic downgrade -1


# ---------------------------------------------
# 4. 컨테이너 헬스체크 (상태 진단)
# ---------------------------------------------
# DB와 Redis가 정상적으로 명령을 받는지 확인
health:
	@echo "=== Redis healthcheck ==="
	@docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec redis redis-cli ping
	@echo ""
	@echo "=== PostgreSQL healthcheck ==="
	@docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) exec db pg_isready -U doongzi
	@echo ""
	@echo "=== All Containers status ==="
	@docker compose $(COMPOSE_BASE) $(COMPOSE_LOCAL) ps