FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY policies ./policies
COPY skills ./skills
COPY evals ./evals

RUN uv sync --no-dev --extra postgres

ENV AEGIS_DATA_DIR=/data \
    AEGIS_DB_PATH=/data/aegis.db \
    AEGIS_WORKSPACE_DIR=/data/workspace \
    AEGIS_SNAPSHOT_DIR=/data/snapshots

EXPOSE 8000
CMD ["uv", "run", "uvicorn", "aegis.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
