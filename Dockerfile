# syntax=docker/dockerfile:1
#
# The Personal Data Factory dashboard as a container.
#
# The image holds code only. Personal data is never copied in: the data folder
# is mounted at /data when the container starts (see docker-compose.yml).
# Ingesting from phones still happens on the host with the `factory` command;
# this container only reads the warehouse and serves the dashboard.

FROM python:3.12-slim-bookworm

# ffmpeg lets the dashboard play phone voicemail audio (AMR) in a browser.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Dependencies first, in their own layer, so code edits rebuild in seconds.
RUN pip install "duckdb>=1.1" "phonenumbers>=8.13" pillow pillow-heif

COPY pyproject.toml README.md ./
COPY src ./src
# The app runs as the data owner's user id (set in docker-compose.yml), not as
# root, so the code must be readable by any user.
RUN pip install --no-deps . && chmod -R a+rX /app

ENV FACTORY_HOME=/data HOME=/tmp
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/', timeout=3)" || exit 1

# 0.0.0.0 is inside the container only; the compose file publishes the port on 127.0.0.1.
CMD ["factory", "dashboard", "--host", "0.0.0.0", "--port", "8765"]
