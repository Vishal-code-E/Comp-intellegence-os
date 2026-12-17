FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY core ./core
COPY contracts ./contracts
COPY api ./api
COPY worker ./worker
RUN pip install --no-cache-dir -e .
COPY alembic.ini ./
COPY migrations ./migrations
COPY tests/fixtures ./tests/fixtures
RUN useradd --create-home --uid 10001 comi \
    && install -d -o 10001 -g 10001 /data/evidence /run/comi-render
ENV COMI_EVIDENCE_DIR=/data/evidence
USER comi
