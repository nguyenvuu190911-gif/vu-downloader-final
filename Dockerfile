FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg aria2 curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Deno for YouTube n-sig JS challenges
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh

# Install yt-dlp nightly with curl_cffi (Chrome impersonation for TikTok/Douyin/IG)
RUN pip install --no-cache-dir -U --pre "yt-dlp[default,curl-cffi]"

# Non-root user UID 1000 (Hugging Face Spaces standard)
RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user:user . /app
RUN mkdir -p /app/icons /app/temp \
    && for f in apple-touch-icon.png icon-192.png icon-512.png vu_face.png; do \
         if [ -f "/app/$f" ] && [ ! -f "/app/icons/$f" ]; then mv "/app/$f" "/app/icons/$f"; fi; \
       done \
    && rm -rf /app/__pycache__ \
    && chown -R user:user /app

USER user
EXPOSE 7860

CMD ["python", "server.py"]
