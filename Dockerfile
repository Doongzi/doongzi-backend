# 1. Base Image (Python 3.12 Slim)
FROM python:3.12-slim

# 2. Set Environment Variables
# PYTHONDONTWRITEBYTECODE: 파이썬 캐시(.pyc) 생성 방지 (컨테이너 용량 절약)
# PYTHONUNBUFFERED: 로그가 버퍼링 없이 즉시 찍히도록 설정 (디버깅 필수)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 3. Work Directory
WORKDIR /app

# 4. Install System Dependencies (PostgreSQL 등 빌드에 필요한 최소 패키지)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# 5. Install Python Dependencies (Layer Caching 활용)
# 코드가 바뀔 때마다 패키지를 다시 설치하지 않도록 requirements만 먼저 복사
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 6. Copy Project Code
COPY . .

# 7. Execution Command (docker-compose에서 덮어씌움)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]