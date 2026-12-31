FROM cgr.dev/chainguard/wolfi-base:latest

RUN apk add --no-cache python-3.12 && \
    ln -sf /usr/bin/python3.12 /usr/bin/python3 && \
    mkdir -p /app && \
    chown 65532:65532 /app

COPY --chown=65532:65532 sandbox-runner/launcher.py /app/launcher.py
RUN chmod 0555 /app/launcher.py

USER 65532:65532
WORKDIR /tmp
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    PYTHONUTF8=1

ENTRYPOINT ["python3", "-I", "-B", "/app/launcher.py"]
