FROM brainicism/bgutil-ytdlp-pot-provider:2.0.2-deno AS bgutil

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    DENO_DIR=/opt/bgutil/.cache/deno \
    DENO_NO_PROMPT=1 \
    DENO_NO_UPDATE_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg aria2 curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Copy Deno + prebuilt BgUtils PO Token server (zero build time!)
COPY --from=bgutil /usr/bin/deno /usr/local/bin/deno
COPY --from=bgutil /app /opt/bgutil

# Install curl_cffi, yt-dlp-ejs, bgutil PO Token plugin, and GitHub nightly yt-dlp (visionos 4K!)
RUN pip install --no-cache-dir -U "yt-dlp[default,curl-cffi]" bgutil-ytdlp-pot-provider \
    && curl -fsSL https://github.com/yt-dlp/yt-dlp-nightly-builds/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp \
    && chmod +x /usr/local/bin/yt-dlp

# Non-root user UID 1000
RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user:user . /app
RUN mkdir -p /app/icons /app/temp \
    && for f in apple-touch-icon.png icon-192.png icon-512.png vu_face.png; do \
         if [ -f "/app/$f" ] && [ ! -f "/app/icons/$f" ]; then mv "/app/$f" "/app/icons/$f"; fi; \
       done \
    && rm -rf /app/__pycache__ \
    && chown -R user:user /app /opt/bgutil

USER user
EXPOSE 7860

CMD ["sh", "-c", "deno run --allow-env --allow-net --allow-ffi=/opt/bgutil/node_modules --allow-read=/opt/bgutil/node_modules /opt/bgutil/src/main.ts --host 127.0.0.1 --port 4416 & exec python server.py"]
