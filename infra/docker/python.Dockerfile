FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY packages ./packages
COPY services ./services
RUN pip install --no-cache-dir -e .
COPY alembic.ini ./
COPY migrations ./migrations
COPY tests/fixtures ./tests/fixtures
RUN useradd --create-home --uid 10001 comi && mkdir -p /data/evidence && chown comi /data/evidence
ENV COMI_EVIDENCE_DIR=/data/evidence
USER comi
