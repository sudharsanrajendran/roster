# Backend API container (FastAPI + uvicorn). Works on Azure App Service / Container Apps, Render, Railway, Fly.io.
# Uploaded workbooks, generated files, history and saved mappings are written below /data:
# mount a persistent volume there, and run ONE instance with ONE worker (the JSON stores are file based).
FROM python:3.14-slim

# NOC_AUTH_REQUIRED=true: a hosted backend never runs without sign-in - start-up fails unless NOC_AUTH_* are set.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    NOC_DATA_DIR=/data/data \
    NOC_UPLOAD_DIR=/data/uploads \
    NOC_OUTPUT_DIR=/data/outputs \
    PORT=8000 \
    NOC_AUTH_REQUIRED=true

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/data /data/uploads /data/outputs \
    && chown -R appuser:appuser /data
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/api/health', timeout=4)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
