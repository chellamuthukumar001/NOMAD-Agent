# Stage 1: Build the bright React + TypeScript + Tailwind NOMAD Studio dashboard
FROM node:22-alpine AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

# Stage 2: Python runtime serving both FastAPI API/WebSocket and built SPA
# Defaults to port 7860 for Hugging Face Spaces (override with PORT=8000 for Compose).
FROM python:3.12-slim

RUN useradd -m -u 1000 user \
    && mkdir -p /app /data/workspace /data/snapshots /data/skills \
    && chown -R user:user /app /data

WORKDIR /app
RUN pip install --no-cache-dir uv

COPY --chown=user:user pyproject.toml uv.lock README.md ./
COPY --chown=user:user src ./src
COPY --chown=user:user policies ./policies
COPY --chown=user:user skills ./skills
COPY --chown=user:user evals ./evals
COPY --from=web-build --chown=user:user /web/dist ./web/dist

USER user
ENV HOME=/home/user \
    PATH="/home/user/.local/bin:$PATH" \
    PORT=7860 \
    NOMAD_DATA_DIR=/data \
    NOMAD_DB_PATH=/data/nomad.db \
    NOMAD_WORKSPACE_DIR=/data/workspace \
    NOMAD_SNAPSHOT_DIR=/data/snapshots \
    NOMAD_SKILLS_DIR=/data/skills \
    NOMAD_SANDBOX_BACKEND=local_dev \
    NOMAD_PROVIDER=openrouter \
    NOMAD_OPENROUTER_MODEL=openrouter/free

RUN uv sync --no-dev --extra postgres

EXPOSE 7860
CMD ["sh", "-c", "exec uv run uvicorn nomad.api.app:create_app --factory --host 0.0.0.0 --port ${PORT:-7860}"]
