FROM node:22-bookworm AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils nodejs ca-certificates && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend /app/backend
COPY cursor /app/cursor
COPY scripts /app/scripts
COPY --from=web /web/dist /app/web/dist
ENV RESEARCH_DB_PATH=/data/research.sqlite
ENV JUJU_WEB_DIST=/app/web/dist
ENV JUJU_HOSTED_WORKER=0
ENV JUJU_LIVE_COLLECTION=0
RUN groupadd --system juju && useradd --system --gid juju --home-dir /data juju && mkdir -p /data && chown juju:juju /data
USER juju
EXPOSE 8000
CMD ["bash", "scripts/start-standalone.sh"]
