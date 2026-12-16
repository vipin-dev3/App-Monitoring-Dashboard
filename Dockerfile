# syntax=docker/dockerfile:1
FROM python:3.15-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md* ./
COPY app ./app
COPY dashboard ./dashboard
COPY scripts ./scripts

RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install .

FROM python:3.15-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

RUN groupadd --gid 1000 pulsewatch \
    && useradd --uid 1000 --gid pulsewatch --shell /bin/bash --create-home pulsewatch \
    && apt-get update && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv
COPY app ./app
COPY dashboard ./dashboard
COPY migrations ./migrations
COPY scripts ./scripts
COPY alembic.ini pyproject.toml ./

RUN chmod +x /app/scripts/entrypoint.sh && chown -R pulsewatch:pulsewatch /app

USER pulsewatch

EXPOSE 8000 8501

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
CMD ["api"]
