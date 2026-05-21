import ssl

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "doongzi",
    broker=settings.redis_celery_broker_url,
    backend=settings.redis_celery_backend_url,
    # Worker 시작 시 자동으로 discover할 태스크 모듈 목록
    include=[
        "app.domains.auth.tasks",
        "app.domains.checklist.tasks",
        "app.domains.clause.tasks",
    ],
)

celery_app.conf.update(
    # 직렬화 포맷
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    # 시간대
    timezone="Asia/Seoul",
    enable_utc=True,
    # 태스크 상태 추적 (PENDING → STARTED → SUCCESS/FAILURE)
    task_track_started=True,
    # 결과 만료 시간: 1시간
    result_expires=3600,
    # 재시도 설정: 최대 3회, 60초 간격
    task_max_retries=3,
    task_default_retry_delay=60,
)

celery_app.conf.task_routes = {
    "issuance.*": {"queue": "issuance"},
    "ocr.*": {"queue": "ocr"},
    "ledger.*": {"queue": "ledger_parse"},
    "clause.*": {"queue": "clause"},
}

# 5분마다 PENDING/PROCESSING 고착 태스크를 FAILED로 자동 정리 (backend worker 실행)
celery_app.conf.beat_schedule = {
    "cleanup-stale-tasks": {
        "task": "beat.cleanup_stale_tasks",
        "schedule": crontab(minute="*/5"),
    },
}

# rediss:// 사용 시 ssl_cert_reqs 명시 필요 (ElastiCache는 VPC 내부 통신이므로 CERT_NONE)
if settings.REDIS_TLS:
    _ssl = {"ssl_cert_reqs": ssl.CERT_NONE}
    celery_app.conf.broker_use_ssl = _ssl
    celery_app.conf.redis_backend_use_ssl = _ssl
