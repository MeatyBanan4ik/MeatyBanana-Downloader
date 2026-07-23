FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install --no-install-recommends -y ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 bot

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY yt_dlp_plugins ./yt_dlp_plugins
RUN python -m pip install .

USER bot
CMD ["python", "-m", "src.bot"]
