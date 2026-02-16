디렉토리 구조
```
── app/
    ├── main.py           # 전체 앱 실행
    │
    ├── core/             # [공통] 설정, 보안
    │   ├── config.py
    │   └── celery_app.py # [설정] Celery & Redis 연결 설정
    │
    ├── db/               # [공통] DB 세션 관리, SessionLocal
    │
    ├── models/           # [공통] ★ DB 테이블 정의 (순환 참조 방지)
    │   ├── __init__.py   # 모든 모델 import
    │   ├── user.py
    │   └── checklist.py
    |
    ├── ai_engine/        # [공통] AI 로직
    │
    └── domains/          # ★ 여기가 충돌 방지 구역!
        ├── auth/
        │   ├── router.py     # API URL 정의
        │   ├── service.py    # 비즈니스 로직
        │   └── schemas.py    # Pydantic (입출력 DTO)
        │
        ├── checklist/
        │   ├── router.py      # API 정의
        │   ├── service.py     # 로직 (Task 호출)
        │   ├── schemas.py     # DTO
        │   ├── ai_client.py   # AI 관련 보조 로직: 통신 에러 처리, 타임아웃 관리, 데이터 포맷팅
        │   └── tasks.py       # [워커] 집 컴퓨터가 실행할 코드
        │
        └── profile/
            ├── router.py
            ├── service.py
            └── schemas.py
```

최종수정: 정현, 26/02/16, 월