# =====================================================================================
# TestFlow AI: one image that serves the API, the dashboard (static files) and the practice shop.
# Built for Hugging Face Spaces (Docker SDK): defaults to port 7860, runs as user id 1000.
# Render injects PORT at runtime; the process and health check both follow that value.
# =====================================================================================

# ---------- 1. Frontend: build the dashboard as plain static files ----------
FROM node:22-slim AS frontend-build

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./

# NEXT_EXPORT makes `next build` write static files to out/.
# "same-origin" = the dashboard calls the API on the same site that serves it.
ENV NEXT_EXPORT=1 \
    NEXT_PUBLIC_API_URL=same-origin
RUN npm run build


# ---------- 2. Backend runtime: Python + Chromium ----------
# Pinned to Debian 12 (bookworm): a release Playwright's --with-deps explicitly supports,
# so the base image cannot silently move to a different Debian.
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers \
    PORT=7860

WORKDIR /app

# 2a. System libraries needed BEFORE the first `playwright` command can even start.
# The `playwright` command runs a bundled Node.js program, and that program needs libatomic.so.1.
# `playwright install --with-deps` is itself run by that program, so it cannot install this
# library for itself. It has to come from here.
RUN if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        sed -i 's|http://|https://|g' /etc/apt/sources.list.d/debian.sources; \
    fi \
 && echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-retries \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates libatomic1 \
 && rm -rf /var/lib/apt/lists/*

# 2b. Python dependencies (requirements-week2.txt starts with "-r requirements.txt").
COPY backend/requirements.txt backend/requirements-week2.txt ./
RUN pip install -r requirements-week2.txt

# 2c. Fail early, and say exactly what is missing, if the Playwright driver cannot load its libraries.
RUN NODE="$(python -c 'import os, playwright; print(os.path.join(os.path.dirname(playwright.__file__), "driver", "node"))')" \
 && echo "Playwright driver: $NODE" \
 && if ldd "$NODE" | grep "not found"; then \
        echo "ERROR: the Playwright driver is missing the shared libraries listed above"; exit 1; \
    fi

# 2d. Chromium and the system libraries it needs. This step runs its own apt-get update.
RUN playwright install --with-deps chromium firefox webkit \
 && rm -rf /var/lib/apt/lists/* \
 && chmod -R a+rX /opt/pw-browsers

# 2e. The application.
COPY backend/app ./app
COPY demo-site ./demo-site
COPY deploy/cassette.json ./cassette.json
COPY --from=frontend-build /frontend/out ./static

# Hugging Face runs the container as user id 1000. The app only writes to /data.
RUN useradd --uid 1000 --create-home appuser \
 && mkdir -p /data \
 && chown appuser:appuser /data
USER appuser

# Demo configuration. Visitors can only run the built-in scenarios; the AI's answers are replayed.
# ALLOW_PRIVATE_URLS must be true: the practice shop is served by this same container.
# That is safe in demo mode because visitors cannot type a URL.
# REQUIRE_APPROVAL only has an effect with AGENT_ENGINE=graph; the loop engine ignores it.
ENV DEMO_MODE=true \
    HEADLESS=true \
    BROWSER_NO_SANDBOX=true \
    USE_VISION=false \
    MAX_ACTIONS_PER_CALL=1 \
    MAX_CONCURRENT_RUNS=1 \
    RATE_LIMIT_PER_MINUTE=4 \
    DATA_DIR=/data \
    DATABASE_URL=sqlite+aiosqlite:////data/testflow.db \
    STATIC_DIR=/app/static \
    DEMO_SITE_DIR=/app/demo-site \
    LLM_CASSETTE_PATH=/app/cassette.json \
    LLM_CASSETTE_MODE=replay \
    LLM_REPLAY_DELAY_SECONDS=2 \
    ALLOW_PRIVATE_URLS=true \
    REQUIRE_APPROVAL=true \
    AGENT_ENGINE=loop

# EXPOSE documents the local/Hugging Face default. Render's injected PORT takes precedence.
EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import os, urllib.request; port = os.getenv('PORT', '7860'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=4)" || exit 1

# Use Render's PORT when present; retain 7860 for local Docker and Hugging Face Spaces.
# Derive the demo shop URL from the same port unless an explicit URL was supplied.
CMD ["sh", "-c", "export DEMO_BASE_URL=\"${DEMO_BASE_URL:-http://localhost:${PORT:-7860}/demo-shop/}\"; exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port \"${PORT:-7860}\""]
