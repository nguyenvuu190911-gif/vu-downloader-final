"""
VU DOWNLOADER FINAL — iPhone 12 Direct Downloader & Streamer
Full feature set:
  1. Direct Phone Download with Realtime Progress Queue (/api/prepare_phone_download, /api/job_status)
  2. Guaranteed iPhone Camera Roll Codecs (H.264 + AAC + faststart MP4) via yt-dlp sort + ffprobe/ffmpeg verify
  3. Direct Inline AVPlayer Streaming with full HTTP 206 Partial Content Range support (/api/view_video/<name>)
  4. Direct Stream Endpoint for Apple Shortcuts (/api/stream_direct)
  5. Desktop Downloader Bridge Proxy (/api/download, /api/ping) & Recent Files (/api/recent_files)
  6. Embeddable in Vu Downloader Final.exe via start_server_thread()
"""

import os
import sys
import re
import json
import glob
import uuid
import time
import base64
import shutil
import socket
import ssl
import threading
import subprocess
import urllib.parse
import unicodedata
import http.server
import urllib.request
import urllib.error

# === Config ===
IS_WINDOWS = (sys.platform == "win32")
CLOUD_MODE = (not IS_WINDOWS) or bool(os.environ.get("PORT")) or bool(os.environ.get("SPACE_ID"))
PWA_PORT = int(os.environ.get("PORT", 7788))
PWA_HTTPS_PORT = 7789
BRIDGE_PORTS = [6886, 6887, 6888]
PWA_DIR = os.path.dirname(os.path.abspath(__file__))
PERSISTENT_TEMP = r"D:\kenthoinach\iphone_pwa\temp"
TEMP_DIR = PERSISTENT_TEMP if (IS_WINDOWS and os.path.isdir(r"D:\kenthoinach\iphone_pwa")) else os.path.join(PWA_DIR, "temp")
DESKTOP_DIR = os.path.expanduser(r"~\Desktop") if IS_WINDOWS else TEMP_DIR

os.makedirs(TEMP_DIR, exist_ok=True)

# Active background jobs for iPhone downloads
JOBS = {}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".srt": "text/plain; charset=utf-8",
    ".vtt": "text/vtt; charset=utf-8",
    ".shortcut": "application/octet-stream",
    ".mobileconfig": "application/x-apple-aspen-config",
    ".cer": "application/pkix-cert",
}


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def get_mdns_host():
    try:
        return f"{socket.gethostname()}.local"
    except Exception:
        return "localhost"


def _find_ytdlp_exe():
    p = shutil.which("yt-dlp")
    if p:
        return p
    for ver in ("312", "313", "311", "310"):
        cand = os.path.expandvars(rf"%LOCALAPPDATA%\Programs\Python\Python{ver}\Scripts\yt-dlp.exe")
        if os.path.isfile(cand):
            return cand
    return "yt-dlp"


def _find_ffmpeg_dir():
    p = shutil.which("ffmpeg")
    if p:
        return os.path.dirname(p)
    winget_dir = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if os.path.isdir(winget_dir):
        for root, _dirs, files in os.walk(winget_dir):
            if "ffmpeg.exe" in files:
                return root
    return None


def _find_deno_exe():
    p = shutil.which("deno")
    if p:
        return p
    winget_dir = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if os.path.isdir(winget_dir):
        for root, _dirs, files in os.walk(winget_dir):
            if "deno.exe" in files:
                return os.path.join(root, "deno.exe")
    for cand in (r"C:\Program Files\deno\deno.exe", os.path.expandvars(r"%USERPROFILE%\.deno\bin\deno.exe")):
        if os.path.isfile(cand):
            return cand
    return None


def _find_ffprobe_exe():
    p = shutil.which("ffprobe")
    if p:
        return p
    ffdir = _find_ffmpeg_dir()
    if ffdir:
        cand = os.path.join(ffdir, "ffprobe.exe")
        if os.path.isfile(cand):
            return cand
    return "ffprobe"


def _derive_referer(url):
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}/"
    except Exception:
        pass
    return ""


def find_bridge_port():
    for port in BRIDGE_PORTS:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/ping", method="GET")
            with urllib.request.urlopen(req, timeout=1) as resp:
                data = json.loads(resp.read())
                if data.get("status") == "ok":
                    return port
        except Exception:
            continue
    return None


def _cleanup_old_temp_files(max_age_sec=7200):
    if not CLOUD_MODE:
        return
    now = time.time()
    try:
        for p in glob.glob(os.path.join(TEMP_DIR, "*")):
            if os.path.basename(p) == "yt_cookies.txt":
                continue
            if os.path.isfile(p) and (now - os.path.getmtime(p)) > max_age_sec:
                try:
                    os.remove(p)
                except Exception:
                    pass
    except Exception:
        pass


def get_recent_downloaded_files(limit=12):
    extensions = ("*.mp4", "*.mov", "*.mp3", "*.m4a", "*.mkv", "*.webm")
    found = []
    frag_re = re.compile(r"\.(f\d+|temp|part|ytdl)\.", re.I)
    search_dirs = [TEMP_DIR] if CLOUD_MODE else [TEMP_DIR, DESKTOP_DIR, "D:\\"]
    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        for ext in extensions:
            for p in glob.glob(os.path.join(d, ext)):
                basename = os.path.basename(p)
                if frag_re.search(basename) or basename.endswith((".part", ".ytdl", ".temp.mp4")):
                    continue
                try:
                    st = os.stat(p)
                    if st.st_size < 10240:
                        continue
                    found.append({
                        "name": basename,
                        "path": p,
                        "size": st.st_size,
                        "size_mb": round(st.st_size / (1024 * 1024), 2),
                        "mtime": st.st_mtime,
                        "ext": os.path.splitext(p)[1].lower().lstrip(".")
                    })
                except Exception:
                    pass
    seen = {}
    for item in sorted(found, key=lambda x: x["mtime"], reverse=True):
        if item["name"] not in seen:
            seen[item["name"]] = item
    return list(seen.values())[:limit]


def _probe_codecs(filepath):
    """Return (video_codec, audio_codec) lowercase strings via ffprobe."""
    ffprobe_exe = _find_ffprobe_exe()
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    v_codec, a_codec = "", ""
    try:
        res = subprocess.run(
            [ffprobe_exe, "-v", "error", "-show_entries", "stream=codec_type,codec_name",
             "-of", "json", filepath],
            capture_output=True, text=True, timeout=15, creationflags=creationflags
        )
        if res.returncode == 0:
            info = json.loads(res.stdout)
            for s in info.get("streams", []):
                if s.get("codec_type") == "video" and not v_codec:
                    v_codec = (s.get("codec_name") or "").lower()
                elif s.get("codec_type") == "audio" and not a_codec:
                    a_codec = (s.get("codec_name") or "").lower()
    except Exception:
        pass
    return v_codec, a_codec


def _ensure_iphone_camera_roll_mp4(filepath, job=None):
    """Ensure MP4 uses H.264/HEVC + AAC with faststart so iPhone 12 Camera Roll accepts it 100%."""
    if not filepath.lower().endswith(".mp4"):
        return filepath

    v_codec, a_codec = _probe_codecs(filepath)
    v_ok = v_codec in ("h264", "hevc")
    a_ok = (a_codec == "") or (a_codec in ("aac", "alac", "mp3"))

    if v_ok and a_ok:
        return filepath

    ffdir = _find_ffmpeg_dir()
    ffmpeg_bin = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    ffmpeg_exe = shutil.which("ffmpeg") or (os.path.join(ffdir, ffmpeg_bin) if ffdir else ffmpeg_bin)
    tmp_out = filepath[:-4] + "_ioscompat.mp4"

    if job:
        job["status"] = "converting"
        job["progress"] = "Tối ưu H.264/AAC cho iPhone..."

    cmd = [ffmpeg_exe, "-y", "-i", filepath]
    if v_ok:
        cmd.extend(["-c:v", "copy"])
    else:
        preset = "ultrafast" if CLOUD_MODE else "fast"
        if CLOUD_MODE:
            cmd.extend(["-threads", "1"])
        cmd.extend(["-c:v", "libx264", "-preset", preset, "-crf", "20", "-pix_fmt", "yuv420p"])

    if a_codec:
        if a_ok:
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])

    cmd.extend(["-movflags", "+faststart", tmp_out])

    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=creationflags)
        if res.returncode == 0 and os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 10000:
            os.remove(filepath)
            os.rename(tmp_out, filepath)
    except Exception:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except Exception:
                pass
    return filepath


def run_phone_download_worker(job_id, url, quality):
    """Downloads & prepares iPhone Camera Roll compatible media file."""
    job = JOBS.get(job_id)
    if not job:
        return

    job["status"] = "downloading"
    job["progress"] = "0%"

    prefix = f"vu_{job_id}_"
    out_template = os.path.join(TEMP_DIR, f"{prefix}%(title).70B.%(ext)s")
    u_low = url.lower()

    ytdlp_exe = _find_ytdlp_exe()
    ffmpeg_dir = _find_ffmpeg_dir()
    deno_exe = _find_deno_exe()

    cmd = [
        ytdlp_exe,
        "--newline",
        "--no-mtime",
        "--no-warnings",
        "--windows-filenames",
        "--socket-timeout", "25",
        "--retries", "10",
        "--fragment-retries", "10",
        "--retry-sleep", "fragment:3",
        "--retry-sleep", "http:3",
        "-o", out_template,
    ]

    if ffmpeg_dir:
        cmd.extend(["--ffmpeg-location", ffmpeg_dir])

    if quality == "mp3":
        cmd.extend(["-x", "--audio-format", "mp3", "--audio-quality", "0", "-f", "ba/b"])
    elif quality == "audio":
        cmd.extend(["-x", "--audio-format", "m4a", "--audio-quality", "0", "-f", "ba/b"])
    else:
        max_h = 720 if quality == "720" else (480 if quality == "480" else 1080)
        # Prefer native H.264 (avc1) + AAC (mp4a) so iOS Photos & Safari play natively without AV1/Opus failure
        fmt = (
            f"bestvideo[vcodec^=avc1][height<={max_h}]+bestaudio[acodec^=mp4a]/"
            f"bestvideo[vcodec^=avc1][height<={max_h}]+bestaudio/"
            f"best[ext=mp4][vcodec^=avc1][height<={max_h}]/"
            f"bestvideo[height<={max_h}]+bestaudio/best[height<={max_h}]/best"
        )
        cmd.extend([
            "-f", fmt,
            "-S", f"vcodec:h264,res:{max_h},acodec:m4a",
            "--merge-output-format", "mp4",
            "--postprocessor-args", "Merger+ffmpeg:-movflags +faststart"
        ])

    # Platform anti-bot / JS solver parity with Desktop engine
    if any(k in u_low for k in ("tiktok.com", "vm.tiktok", "vt.tiktok", "instagram.com", "instagr.am", "douyin.com", "iesdouyin.com", "v.douyin.com")):
        cmd.extend(["--impersonate", "chrome"])
    if "douyin.com" in u_low or "iesdouyin.com" in u_low:
        cmd.extend(["--referer", "https://www.douyin.com/"])

    if "youtube.com" in u_low or "youtu.be" in u_low:
        cmd.extend(["--extractor-args", "youtube:player_client=default,android_vr"])
        cookies_file = os.path.join(TEMP_DIR, "yt_cookies.txt")
        if os.path.isfile(cookies_file):
            cmd.extend(["--cookies", cookies_file])
        if deno_exe:
            cmd.extend(["--js-runtimes", f"deno:{deno_exe}"])

    if ".m3u8" in u_low or ".mpd" in u_low or "/hls/" in u_low:
        cmd.extend(["--concurrent-fragments", "16", "--http-chunk-size", "10M", "--throttled-rate", "100K"])
        ref = _derive_referer(url)
        if ref:
            cmd.extend(["--referer", ref, "--add-header", f"Origin: {ref.rstrip('/')}"])

    cmd.append(url)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        )

        last_err = ""
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            if "ERROR" in line:
                last_err = line
            pct = re.search(r'(\d+\.?\d*)%', line)
            speed = re.search(r'at\s+(\S+)', line)
            eta = re.search(r'ETA\s+(\S+)', line)
            if pct:
                job["progress"] = f"{float(pct.group(1)):.0f}%"
                if speed:
                    job["speed"] = speed.group(1)
                if eta:
                    job["eta"] = eta.group(1)
            elif "[Merger]" in line or "[ExtractAudio]" in line:
                job["status"] = "converting"
                job["progress"] = "Đang đóng gói MP4 chuẩn iPhone..."

        proc.wait()

        matches = glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
        finished_files = [
            f for f in matches
            if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
        ]

        if not finished_files and ("youtube.com" in u_low or "youtu.be" in u_low):
            fallback_cmd = list(cmd[:-1])
            for idx, tok in enumerate(fallback_cmd):
                if tok.startswith("youtube:player_client="):
                    fallback_cmd[idx] = "youtube:player_client=android_vr"
            fallback_cmd.extend(["--impersonate", "chrome", url])
            proc2 = subprocess.Popen(
                fallback_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
            )
            for line in proc2.stdout:
                line = line.strip()
                if "ERROR" in line:
                    last_err = line
            proc2.wait()
            matches = glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            finished_files = [
                f for f in matches
                if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
            ]

        if finished_files:
            target = finished_files[0]
            if quality not in ("mp3", "audio"):
                target = _ensure_iphone_camera_roll_mp4(target, job=job)

            clean_name = os.path.basename(target).replace(prefix, "")
            # Replace fullwidth colon or special chars so iOS WebShare handles filename cleanly
            clean_name = clean_name.replace("：", " - ").replace("｜", "-")
            final_path = os.path.join(TEMP_DIR, clean_name)
            try:
                if target != final_path:
                    if os.path.exists(final_path):
                        os.remove(final_path)
                    os.rename(target, final_path)
                fname = clean_name
            except Exception:
                fname = os.path.basename(target)

            actual_path = final_path if os.path.isfile(final_path) else target
            job["status"] = "done"
            job["progress"] = "100%"
            job["filename"] = fname
            job["file_size"] = os.path.getsize(actual_path) if os.path.isfile(actual_path) else 0
            job["file_url"] = f"/api/get_temp_file/{urllib.parse.quote(fname)}"
            job["view_url"] = f"/api/view_video/{urllib.parse.quote(fname)}"
        else:
            job["status"] = "error"
            job["error"] = last_err or "Không tải được video từ liên kết này"

    except Exception as e:
        job["status"] = "error"
        job["error"] = str(e)


class PWAHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _safe_write(self, data):
        try:
            self.wfile.write(data)
            return True
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            return False

    def _cors(self, code=200, content_type="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, HEAD")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.send_header("Cache-Control", "no-cache")

    def _find_media_target(self, fname, temp_only=False):
        dirs = [TEMP_DIR] if temp_only else [TEMP_DIR, DESKTOP_DIR, "D:\\"]
        for d in dirs:
            candidate = os.path.join(d, fname)
            if os.path.isfile(candidate):
                return candidate
        return None

    @staticmethod
    def _content_disposition(disp_type, fname):
        ascii_name = unicodedata.normalize("NFKD", fname).encode("ascii", "ignore").decode("ascii")
        ascii_name = re.sub(r'[^A-Za-z0-9._ -]+', '_', ascii_name).strip() or "video.mp4"
        utf8_quoted = urllib.parse.quote(fname, safe="")
        return f"{disp_type}; filename=\"{ascii_name}\"; filename*=UTF-8''{utf8_quoted}"

    def _send_file_with_range(self, target, is_inline=True, send_body=True):
        if not os.path.isfile(target):
            self.send_error(404, "File not found")
            return

        fname = os.path.basename(target)
        file_size = os.path.getsize(target)
        ext = os.path.splitext(target)[1].lower()
        ct = MIME.get(ext, "video/mp4" if is_inline else "application/octet-stream")
        disp_type = "inline" if is_inline else "attachment"
        cd_header = self._content_disposition(disp_type, fname)

        range_header = self.headers.get("Range")
        if range_header:
            m = re.match(r"bytes=(\d+)-(\d*)", range_header.strip())
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else file_size - 1
                end = min(end, file_size - 1)
                if start > end or start >= file_size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.end_headers()
                    return
                length = end - start + 1

                self.send_response(206)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Disposition", cd_header)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()

                if not send_body:
                    return
                try:
                    with open(target, "rb") as f:
                        f.seek(start)
                        remaining = length
                        while remaining > 0:
                            buf = f.read(min(65536, remaining))
                            if not buf or not self._safe_write(buf):
                                break
                            remaining -= len(buf)
                except Exception:
                    pass
                return

        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(file_size))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", cd_header)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        if not send_body:
            return
        try:
            with open(target, "rb") as f:
                while chunk := f.read(65536):
                    if not self._safe_write(chunk):
                        break
        except Exception:
            pass

    def do_OPTIONS(self):
        self._cors(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/view_video/"):
            fname = urllib.parse.unquote(path.replace("/api/view_video/", "", 1))
            target = self._find_media_target(fname)
            self._send_file_with_range(target or "", is_inline=True, send_body=False)
            return
        if path.startswith("/api/get_temp_file/"):
            fname = urllib.parse.unquote(path.replace("/api/get_temp_file/", "", 1))
            target = self._find_media_target(fname, temp_only=True)
            self._send_file_with_range(target or "", is_inline=False, send_body=False)
            return
        if path.startswith("/api/download_file/"):
            fname = urllib.parse.unquote(path.replace("/api/download_file/", "", 1))
            target = self._find_media_target(fname)
            self._send_file_with_range(target or "", is_inline=False, send_body=False)
            return
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/ping":
            port = find_bridge_port() if not CLOUD_MODE else None
            payload = {
                "status": "ok" if (port or CLOUD_MODE) else "pc_only",
                "app": "VU DOWNLOADER FINAL",
                "version": "3.2.0",
                "edition": "Cloud 24/7 Standalone" if CLOUD_MODE else "iPhone 12 Liquid Glass",
                "cloud_mode": CLOUD_MODE,
                "bridge_connected": bool(port),
                "bridge_port": port,
                "local_ip": get_local_ip(),
                "mdns_host": get_mdns_host()
            }
            body = json.dumps(payload).encode("utf-8")
            self._cors(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)
            return

        if path == "/VU_DOWNLOADER_FINAL.mobileconfig":
            host_hdr = (self.headers.get("Host") or "").strip()
            is_local_host = (
                not host_hdr
                or ".local" in host_hdr
                or host_hdr.startswith(("127.", "192.168.", "10.", "localhost"))
            )
            if not is_local_host:
                icon_path = os.path.join(PWA_DIR, "icons", "icon-512.png")
                icon_b64 = ""
                if os.path.isfile(icon_path):
                    with open(icon_path, "rb") as f:
                        icon_b64 = base64.b64encode(f.read()).decode("utf-8")
                clip_uuid = str(uuid.uuid4()).upper()
                prof_uuid = str(uuid.uuid4()).upper()
                mc_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>PayloadContent</key>
    <array>
        <dict>
            <key>FullScreen</key>
            <true/>
            <key>Icon</key>
            <data>{icon_b64}</data>
            <key>IsRemovable</key>
            <true/>
            <key>Label</key>
            <string>VU DOWNLOADER</string>
            <key>PayloadDescription</key>
            <string>VU DOWNLOADER FINAL Cloud 24/7</string>
            <key>PayloadDisplayName</key>
            <string>VU DOWNLOADER FINAL</string>
            <key>PayloadIdentifier</key>
            <string>com.phongvu.downloader.cloudclip</string>
            <key>PayloadType</key>
            <string>com.apple.webClip.managed</string>
            <key>PayloadUUID</key>
            <string>{clip_uuid}</string>
            <key>PayloadVersion</key>
            <integer>1</integer>
            <key>Precomposed</key>
            <true/>
            <key>URL</key>
            <string>https://{host_hdr}/</string>
        </dict>
    </array>
    <key>PayloadDisplayName</key>
    <string>VU DOWNLOADER FINAL</string>
    <key>PayloadIdentifier</key>
    <string>com.phongvu.downloader.cloud</string>
    <key>PayloadOrganization</key>
    <string>Phong Vu</string>
    <key>PayloadRemovalDisallowed</key>
    <false/>
    <key>PayloadType</key>
    <string>Configuration</string>
    <key>PayloadUUID</key>
    <string>{prof_uuid}</string>
    <key>PayloadVersion</key>
    <integer>1</integer>
</dict>
</plist>""".encode("utf-8")
                self._cors(200, "application/x-apple-aspen-config")
                self.send_header("Content-Disposition", 'attachment; filename="VU_DOWNLOADER_FINAL.mobileconfig"')
                self.send_header("Content-Length", str(len(mc_xml)))
                self.end_headers()
                self._safe_write(mc_xml)
                return

        if path == "/api/job_status":
            query = urllib.parse.parse_qs(parsed.query)
            job_id = query.get("id", [""])[0]
            job = JOBS.get(job_id)
            if job:
                body = json.dumps(job).encode("utf-8")
                self._cors(200)
            else:
                body = json.dumps({"status": "not_found"}).encode("utf-8")
                self._cors(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)
            return

        if path == "/api/stream_direct":
            query = urllib.parse.parse_qs(parsed.query)
            url = query.get("url", [""])[0].strip()
            quality = query.get("quality", ["best"])[0]
            if not url:
                self.send_error(400, "Missing url parameter")
                return

            job_id = str(uuid.uuid4())[:8]
            JOBS[job_id] = {
                "id": job_id,
                "url": url,
                "quality": quality,
                "status": "queued",
                "progress": "0%",
                "created_at": time.time()
            }
            run_phone_download_worker(job_id, url, quality)
            job = JOBS.get(job_id)
            if job and job.get("status") == "done" and job.get("filename"):
                target = os.path.join(TEMP_DIR, job["filename"])
                if os.path.isfile(target):
                    self._send_file_with_range(target, is_inline=True)
                    return
            self.send_error(500, (job or {}).get("error", "Download or conversion failed"))
            return

        if path.startswith("/api/view_video/"):
            fname = urllib.parse.unquote(path.replace("/api/view_video/", "", 1))
            target = self._find_media_target(fname)
            if target:
                self._send_file_with_range(target, is_inline=True)
            else:
                self.send_error(404, "File not found")
            return

        if path.startswith("/api/get_temp_file/"):
            fname = urllib.parse.unquote(path.replace("/api/get_temp_file/", "", 1))
            target = self._find_media_target(fname, temp_only=True)
            if target:
                self._send_file_with_range(target, is_inline=False)
            else:
                self.send_error(404, "File not found")
            return

        if path == "/api/recent_files":
            files = get_recent_downloaded_files(12)
            body = json.dumps({"status": "success", "files": files}).encode("utf-8")
            self._cors(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)
            return

        if path.startswith("/api/download_file/"):
            fname = urllib.parse.unquote(path.replace("/api/download_file/", "", 1))
            target = self._find_media_target(fname)
            if target:
                self._send_file_with_range(target, is_inline=False)
            else:
                self.send_error(404, "File not found")
            return

        if path == "/":
            path = "/index.html"

        file_path = os.path.normpath(os.path.join(PWA_DIR, path.lstrip("/")))
        if not file_path.startswith(os.path.normpath(PWA_DIR)):
            self.send_error(403)
            return

        if os.path.isfile(file_path):
            ext = os.path.splitext(file_path)[1].lower()
            ct = MIME.get(ext, "application/octet-stream")
            with open(file_path, "rb") as f:
                data = f.read()
            self._cors(200, ct)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self._safe_write(data)
        else:
            self.send_error(404)

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            data = json.loads(body.decode("utf-8"))
        except Exception:
            data = {}

        if self.path == "/api/prepare_phone_download":
            _cleanup_old_temp_files()
            url = data.get("url", "").strip()
            quality = data.get("quality", "best")
            if not url:
                resp = json.dumps({"status": "error", "message": "Thiếu liên kết video"}).encode("utf-8")
                self._cors(400)
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self._safe_write(resp)
                return

            job_id = str(uuid.uuid4())[:8]
            JOBS[job_id] = {
                "id": job_id,
                "url": url,
                "quality": quality,
                "status": "queued",
                "progress": "0%",
                "created_at": time.time()
            }
            t = threading.Thread(target=run_phone_download_worker, args=(job_id, url, quality), daemon=True)
            t.start()

            resp = json.dumps({"status": "success", "job_id": job_id}).encode("utf-8")
            self._cors(200)
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self._safe_write(resp)
            return

        if self.path == "/api/info":
            url = data.get("url", "").strip()
            if not url:
                resp = json.dumps({"status": "error", "message": "Thiếu URL"}).encode("utf-8")
                self._cors(400)
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self._safe_write(resp)
                return

            try:
                ytdlp_exe = _find_ytdlp_exe()
                deno_exe = _find_deno_exe()
                u_low = url.lower()
                cmd = [ytdlp_exe, "--dump-json", "-s", "--no-warnings"]
                if any(k in u_low for k in ("tiktok.com", "instagram.com", "douyin.com", "iesdouyin.com")):
                    cmd.extend(["--impersonate", "chrome"])
                if "youtube.com" in u_low or "youtu.be" in u_low:
                    cmd.extend(["--extractor-args", "youtube:player_client=android_vr,default"])
                    if deno_exe:
                        cmd.extend(["--js-runtimes", f"deno:{deno_exe}"])
                cmd.append(url)

                res = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=45,
                    encoding="utf-8", errors="replace",
                    creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
                )
                if res.returncode == 0 and res.stdout.strip():
                    info = json.loads(res.stdout.splitlines()[0])
                    resp = json.dumps({
                        "status": "success",
                        "title": info.get("title", ""),
                        "thumbnail": info.get("thumbnail", ""),
                        "duration": info.get("duration_string", ""),
                        "uploader": info.get("uploader", ""),
                        "view_count": info.get("view_count", 0)
                    }).encode("utf-8")
                else:
                    resp = json.dumps({"status": "error", "message": "Không trích xuất được thông tin"}).encode("utf-8")
            except Exception as e:
                resp = json.dumps({"status": "error", "message": str(e)}).encode("utf-8")

            self._cors(200)
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self._safe_write(resp)
            return

        if self.path == "/api/download":
            url = data.get("url", "").strip()
            auto_start = data.get("auto_start", True)

            port = find_bridge_port()
            if not port:
                resp = json.dumps({
                    "status": "error",
                    "message": "Chưa mở app VU DOWNLOADER FINAL trên PC!"
                }).encode("utf-8")
                self._cors(503)
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self._safe_write(resp)
                return

            try:
                bridge_body = json.dumps({"url": url, "auto_start": auto_start}).encode("utf-8")
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/add_url",
                    data=bridge_body,
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(req, timeout=5) as resp_obj:
                    result = resp_obj.read()

                self._cors(200)
                self.send_header("Content-Length", str(len(result)))
                self.end_headers()
                self._safe_write(result)
            except Exception as e:
                resp = json.dumps({"status": "error", "message": str(e)}).encode("utf-8")
                self._cors(500)
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self._safe_write(resp)
            return

        self.send_error(404)


class DualStackHTTPServer(http.server.ThreadingHTTPServer):
    """Listen on both IPv6 and IPv4 so mDNS (.local) and IPv4 LAN connect cleanly."""
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def _create_http_server(port=PWA_PORT):
    try:
        return DualStackHTTPServer(("::", port), PWAHandler)
    except Exception:
        return http.server.ThreadingHTTPServer(("0.0.0.0", port), PWAHandler)


def _create_https_server(port=PWA_HTTPS_PORT):
    cert_dir = os.path.join(PWA_DIR, "certs")
    crt_path = os.path.join(cert_dir, "server.crt")
    key_path = os.path.join(cert_dir, "server.key")
    if not (os.path.isfile(crt_path) and os.path.isfile(key_path)):
        return None
    server = _create_http_server(port)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=crt_path, keyfile=key_path)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    return server


def start_server_thread(port=PWA_PORT):
    """Start the iPhone PWA HTTP server in a background daemon thread (safe for embedding)."""
    server = _create_http_server(port)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


def start_https_server_thread(port=PWA_HTTPS_PORT):
    """Start the iPhone PWA HTTPS server (enables Web Share API to Photos) in a daemon thread."""
    server = _create_https_server(port)
    if server is None:
        return None
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


def main():
    local_ip = get_local_ip()
    mdns_host = get_mdns_host()
    server = _create_http_server(PWA_PORT)
    https_server = None
    try:
        https_server = start_https_server_thread(PWA_HTTPS_PORT)
    except Exception:
        https_server = None

    print("=" * 64)
    print("  VU DOWNLOADER FINAL — iPhone 12 Direct Downloader Server v3.2")
    print("=" * 64)
    if https_server:
        print(f"  🔒 iPhone HTTPS (WebShare): https://{mdns_host}:{PWA_HTTPS_PORT}")
    print(f"  🌐 iPhone HTTP (mDNS)     : http://{mdns_host}:{PWA_PORT}")
    print(f"  🌐 iPhone HTTP (LAN)      : http://{local_ip}:{PWA_PORT}")
    print("=" * 64)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
        if https_server:
            https_server.shutdown()


if __name__ == "__main__":
    main()
