FROM node:22-bookworm-slim AS console
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-trixie
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/opt/fastembed TOKENIZERS_PARALLELISM=false
WORKDIR /app
COPY sentinel/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-en-v1.5", threads=2)' \
    && chmod -R a+rX /opt/fastembed
ENV HF_HUB_OFFLINE=1
COPY --chown=10001:10001 sentinel/ ./sentinel/
COPY --from=console --chown=10001:10001 /web/out/ ./sentinel/static/
USER 10001:10001
RUN python -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-en-v1.5", threads=2, local_files_only=True)'
EXPOSE 8080
CMD ["uvicorn", "sentinel.server:app", "--host", "0.0.0.0", "--port", "8080"]
