# Build context is the repository root. One image: the API, the scheduler and the built page.
FROM node:20-alpine@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293 AS frontend
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS subscription-clis
RUN npm install --global --no-audit --no-fund @anthropic-ai/claude-code@2.1.337 @openai/codex@0.174.0

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
COPY backend/src ./src
RUN pip install --no-cache-dir uv==0.7.12 && UV_HTTP_TIMEOUT=300 uv sync --frozen --no-dev

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 FPL_FRONTEND_DIST=/app/frontend-dist
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=frontend /app/dist /app/frontend-dist
COPY --from=subscription-clis /usr/local/bin/node /usr/local/bin/node
COPY --from=subscription-clis /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY backend/src ./src
RUN ln -s ../lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe /usr/local/bin/claude \
    && ln -s ../lib/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex \
    && useradd --uid 10001 --create-home app && mkdir -p /data && chown -R app:app /data /app
USER app
RUN claude --version && codex --version
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"
CMD ["uvicorn", "fpl_agent.api.serve:create_runtime_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--log-level", "warning", "--timeout-graceful-shutdown", "5"]
