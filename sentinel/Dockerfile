FROM node:22-bookworm-slim AS console
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-fund --no-audit
COPY web/ ./
RUN npm run build

FROM cgr.dev/chainguard/python:latest-dev AS builder
USER root
RUN apk add --no-cache libstdc++
WORKDIR /build
COPY sentinel/requirements.txt .
RUN pip install --no-cache-dir --target /opt/pydeps -r requirements.txt
ENV PYTHONPATH=/opt/pydeps FASTEMBED_CACHE_PATH=/opt/fastembed TOKENIZERS_PARALLELISM=false
RUN python -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-en-v1.5", threads=2)' \
    && chmod -R a+rX /opt/pydeps /opt/fastembed

FROM cgr.dev/chainguard/python:latest
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/pydeps:/app \
    FASTEMBED_CACHE_PATH=/opt/fastembed TOKENIZERS_PARALLELISM=false \
    HF_HUB_OFFLINE=1
WORKDIR /app
COPY --from=builder /usr/lib/libstdc++.so* /usr/lib/libgcc_s.so* /usr/lib/
COPY --from=builder --chown=65532:65532 /opt/pydeps /opt/pydeps
COPY --from=builder --chown=65532:65532 /opt/fastembed /opt/fastembed
COPY --chown=65532:65532 sentinel/ ./sentinel/
COPY --from=console --chown=65532:65532 /web/out/ ./sentinel/static/
USER 65532:65532
RUN ["python", "-c", "import sentinel.server; from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', threads=2, local_files_only=True); from sentinel.tools import analyze; assert analyze([1.0, 2.0], 1.5)['breaches'] == 1"]
EXPOSE 8080
CMD ["-m", "uvicorn", "sentinel.server:app", "--host", "0.0.0.0", "--port", "8080"]
