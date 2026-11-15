# ZORA app image: the FastAPI backend serving the built React screen.
# Build from the repository root:  docker build -t zora-app .
# Run with docker compose (see docker-compose.yml and docs/deployment.md).

# 1. Build the React screen.
FROM node:20-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2. The Python app, with the built screen where app/web/main.py looks for it
#    (/srv/zora/frontend/dist, three levels above app/web/main.py).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/zora/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/ ./
COPY --from=frontend /build/frontend/dist /srv/zora/frontend/dist
# The app only reads its files, so it runs as an unprivileged user.
RUN useradd --system --uid 10001 --no-create-home zora
USER zora
EXPOSE 8000
# Migrations run on every start (a no-op when up to date). Only the proxy can reach
# this port, so the X-Forwarded-For address it sets is trusted for sign-in lockout.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.web.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'"]
