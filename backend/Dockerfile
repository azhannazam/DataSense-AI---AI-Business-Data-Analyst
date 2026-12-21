# Build context: the repository root (the evaluation files, samples and scripts are part of the image).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/app/data
WORKDIR /app

COPY backend/pyproject.toml backend/constraints.txt backend/
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('backend/pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt -c backend/constraints.txt

COPY backend/alembic.ini backend/
COPY backend/alembic backend/alembic
COPY backend/app backend/app
COPY evaluation evaluation
COPY sample-data sample-data
COPY scripts scripts

RUN useradd --uid 1000 --create-home app && mkdir data && chown app:app data evaluation/results
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=10s --start-period=60s --retries=4 \
    CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=8)"]
# One process: jobs, the model queue and running questions live in memory.
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
