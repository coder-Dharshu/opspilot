# syntax=docker/dockerfile:1
FROM python:3.13-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY packages/opspilot_common /build/packages/opspilot_common
COPY apps/api/pyproject.toml /build/apps/api/pyproject.toml
COPY apps/api/opspilot_api /build/apps/api/opspilot_api

RUN pip install --upgrade pip && \
    pip install /build/packages/opspilot_common /build/apps/api

FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --system appuser && useradd --system --gid appuser --create-home appuser

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY apps/api/alembic.ini /app/alembic.ini
COPY apps/api/alembic /app/alembic
COPY apps/api/opspilot_api /app/opspilot_api
COPY data /app/data

RUN chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "opspilot_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
