# ── build stage: install dependencies into an isolated prefix ──────────────
FROM python:3.12-slim AS builder

# Wheel-building tooling for any sdist-only deps (none today, cheap insurance)
RUN apt-get update && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /install
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install/deps -r requirements.txt

# ── runtime stage: slim, non-root, no build toolchain ────────────────────────
FROM python:3.12-slim

# Drop root: run as an unprivileged user
RUN useradd --create-home --uid 10001 jandrishti
USER jandrishti

WORKDIR /app

# Dependencies first (cached layer as long as requirements.txt is unchanged)
COPY --from=builder /install/deps /usr/local
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# App code: backend (API + data + pipelines) and frontend (served at /)
COPY --chown=jandrishti:jandrishti backend/ ./backend/
COPY --chown=jandrishti:jandrishti frontend/ ./frontend/

# Defaults; override PORT at runtime (PaaS platforms inject PORT)
ENV PORT=8000 \
    HOST=0.0.0.0

WORKDIR /app/backend
EXPOSE 8000

# exec form so uvicorn receives SIGTERM for clean shutdown
CMD ["sh", "-c", "uvicorn main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000}"]
