FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/next.config.ts frontend/postcss.config.mjs frontend/tsconfig.json ./
COPY frontend/app ./app
COPY frontend/components ./components
COPY frontend/lib ./lib
COPY frontend/public ./public
ARG NEXT_PUBLIC_BACKEND_URL=""
ENV NEXT_TELEMETRY_DISABLED=1 FLUX_EXPORT=1 NEXT_PUBLIC_BACKEND_URL=${NEXT_PUBLIC_BACKEND_URL}
RUN npm run build

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates tini \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 flux
COPY --from=web /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && ffmpeg -version && ffprobe -version && node --version
COPY backend/*.py ./
COPY --from=web /web/out /app/web
ENV FLUX_STATIC_DIR=/app/web PORT=8000 PYTHONDONTWRITEBYTECODE=1
USER flux
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/api/health',timeout=4)"
ENTRYPOINT ["/usr/bin/tini","--"]
CMD ["sh","-c","exec uvicorn main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --ws-max-size 16384 --no-access-log"]
