FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
RUN addgroup --system trustlens && adduser --system --ingroup trustlens --home /app trustlens && mkdir -p /data/uploads /data/index /data/models && chown -R trustlens:trustlens /data /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini
USER trustlens

FROM base AS ai-runtime
USER root
COPY requirements-ai.txt ./requirements-ai.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple torch==2.14.1 torchvision==0.29.1 \
    && pip install --no-cache-dir -r requirements-ai.txt \
    && chown -R trustlens:trustlens /app
USER trustlens

FROM ai-runtime AS api
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]

FROM ai-runtime AS ai-worker
CMD ["celery", "-A", "app.worker.celery_app", "worker", "--loglevel=INFO", "--concurrency=1"]
