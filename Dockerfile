# ---- web UI: built once, on the build machine's own platform (the files are the same for every one)
FROM --platform=$BUILDPLATFORM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY frontend/ ./
RUN npm run build

# ---- app
FROM python:3.12-slim
# The version the app shows: a release's ("0.10.0"), or "dev · abc1234" for a build of a branch.
ARG VERSION=0.10.0
# The folders have the same defaults in backend/app/config.py: set here, they'd win over a user's old names.
ENV EPGALLIGATOR_VERSION=$VERSION \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=ui /ui/dist ./static

VOLUME ["/config"]
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8080\")}/api/health', timeout=4)"
# Starts as root to give /config to an ordinary user, then runs as that user (PUID and PGID).
CMD ["python", "-m", "app.start"]
