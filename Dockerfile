FROM node:22-bookworm-slim AS frontend
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    TUTOR_HOST=0.0.0.0 TUTOR_ALLOW_WILDCARD_BIND=1 TUTOR_PORT=8000 TUTOR_DB=/app/data/tutor.sqlite3
WORKDIR /app
RUN groupadd --system shag \
    && useradd --system --gid shag --no-create-home shag \
    && install -d -o shag -g shag /app/data
COPY app/ app/
COPY scripts/create_test_account.py scripts/create_test_account.py
COPY --from=frontend /build/web/dist/client web/dist/client
USER shag
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).close()"]
CMD ["python", "-m", "app.server"]
