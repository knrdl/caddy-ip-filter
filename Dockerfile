FROM python:3.15-slim

WORKDIR /app

COPY main.py ./

ENV COUNTRIES=
ENV ADDITIONAL_ALLOWED_CIDRS=

ENV OUT_DIR=/out
VOLUME ["/out"]

# Rebuild the allowlist once at container start, then at most once per day.
# Override the interval (seconds) with: docker run -e REBUILD_INTERVAL=3600 ...
ENV REBUILD_INTERVAL=86400
ENV DOWNLOAD_TIMEOUT=60

CMD ["sh", "-c", "set -e; while true; do python3 main.py; sleep ${REBUILD_INTERVAL:-86400}; done"]
