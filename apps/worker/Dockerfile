# syntax=docker/dockerfile:1
FROM python:3.13-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY packages/opspilot_common /build/packages/opspilot_common
COPY apps/worker/pyproject.toml /build/apps/worker/pyproject.toml
COPY apps/worker/opspilot_worker /build/apps/worker/opspilot_worker

RUN pip install --upgrade pip && \
    pip install /build/packages/opspilot_common /build/apps/worker

FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --system appuser && useradd --system --gid appuser --create-home appuser

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY apps/worker/opspilot_worker /app/opspilot_worker

RUN chown -R appuser:appuser /app
USER appuser

CMD ["python", "-m", "opspilot_worker.main"]
