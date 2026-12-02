# syntax=docker/dockerfile:1
# ArchSim AI: one image containing the API and the built web application.

# --- Stage 1: build the React SPA -------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web ./
RUN npm run build

# --- Stage 2: API runtime ----------------------------------------------------
FROM python:3.12-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Source is installed in editable mode so the engine resolves data/ relative to /app.
COPY pyproject.toml README.md ./
COPY engine engine
COPY adapters adapters
RUN pip install -e ".[api,postgres,assistant,adapters]"

COPY apps/api apps/api
COPY data data
COPY challenges challenges
COPY --from=web /web/dist apps/web/dist

RUN useradd --create-home --uid 10001 archsim && chown -R archsim /app
USER archsim

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "app.main:app", "--app-dir", "apps/api", "--host", "0.0.0.0", "--port", "8000"]
