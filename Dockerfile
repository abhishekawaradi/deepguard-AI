FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libgl1 libglib2.0-0 libsndfile1 tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt pyproject.toml alembic.ini ./
RUN python -m pip install --upgrade pip && python -m pip install -r requirements.txt
COPY backend ./backend
COPY ai_engine ./ai_engine
COPY forensics ./forensics
COPY threat_intelligence ./threat_intelligence
COPY README.md ./README.md

RUN useradd --create-home --uid 10001 deepguard \
    && mkdir -p /app/database /app/storage /app/reports /app/tmp \
    && chown -R deepguard:deepguard /app/database /app/storage /app/reports /app/tmp
USER deepguard

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"

CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
