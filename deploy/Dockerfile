# ---------------------------------------------------
# [Stage 1] Builder: uv로 의존성 설치
# ---------------------------------------------------
FROM python:3.12-slim AS builder

# 1. uv 설치 (공식 이미지에서 바이너리 복사, 버전 고정)
COPY --from=ghcr.io/astral-sh/uv:0.9.9 /uv /bin/uv

WORKDIR /app

# 2. 의존성 파일 복사 (requirements.txt 대신!)
COPY pyproject.toml uv.lock ./

# 3. 라이브러리 설치
# --frozen: uv.lock 파일과 일치하는지 엄격하게 확인
# --no-dev: [핵심] 개발용 패키지(pytest, ruff 등)는 설치 안 함 -> 운영 환경 최적화
# --compile: 실행 속도 향상을 위해 바이트코드 컴파일
ENV UV_COMPILE_BYTECODE=1
RUN uv sync --frozen --no-dev --no-install-project


# ---------------------------------------------------
# [Stage 2] Runner: 실제 실행 이미지
# ---------------------------------------------------
FROM python:3.12-slim AS runner

# 1. uv 설치
COPY --from=ghcr.io/astral-sh/uv:0.9.9 /uv /bin/uv

WORKDIR /app

# 1.5. Selenium headless 실행용 시스템 패키지 설치
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-driver \
    fonts-liberation \
    libasound2 \
    libatk-bridge2.0-0 \
    libatk1.0-0 \
    libc6 \
    libcairo2 \
    libcups2 \
    libdbus-1-3 \
    libexpat1 \
    libfontconfig1 \
    libgbm1 \
    libgcc1 \
    libglib2.0-0 \
    libgtk-3-0 \
    libnspr4 \
    libnss3 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libstdc++6 \
    libx11-6 \
    libx11-xcb1 \
    libxcb1 \
    libxcomposite1 \
    libxcursor1 \
    libxdamage1 \
    libxext6 \
    libxfixes3 \
    libxi6 \
    libxrandr2 \
    libxrender1 \
    libxss1 \
    libxtst6 \
    ca-certificates \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# 2. 사용자 권한 분리 (보안)
# -g -u: 그룹(GID), 사용자(UID) 생성
# 보안상 컨테이너를 루트로 실행하지 않기 위함
RUN groupadd -g 1000 appuser && useradd -u 1000 -g appuser -M -s /sbin/nologin appuser

# 3. 파일 소유권 변경
# Builder에서 만든 가상환경(.venv)을 가져오되, 소유자는 'appuser'로 변경
COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv

# 4. 환경변수 설정 (가상환경의 bin 폴더를 PATH 맨 앞에 등록)
ENV PATH="/app/.venv/bin:$PATH"
ENV HOME="/tmp"
ENV XDG_CACHE_HOME="/tmp/.cache"
ENV CHROME_BIN="/usr/bin/chromium"
ENV CHROMEDRIVER_PATH="/usr/bin/chromedriver"

# 5. 소스코드 복사
COPY --chown=appuser:appuser . .

# (선택사항) 만약 앱이 파일을 써야하는 폴더(로그, 업로드)가 있다면 미리 생성 및 권한 부여
# RUN mkdir -p /app/logs && chown -R appuser:appuser /app/logs

# 6. 실행
USER appuser
# uv나 python 명령어가 아니라, 가상환경 내의 uvicorn 바이너리를 직접 실행
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
