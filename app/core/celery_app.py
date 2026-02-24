from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "doongzi",
    broker=settings.redis_broker_url,
    backend=settings.redis_backend_url,
    # Worker 시작 시 자동으로 discover할 태스크 모듈 목록
    include=["app.domains.checklist.tasks"],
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
