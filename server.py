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
import gc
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
import concurrent.futures
import urllib.parse
import unicodedata
import http.server
import urllib.request
import urllib.error

# === Config ===
IS_WINDOWS = (sys.platform == "win32")
IS_IOS_ON_DEVICE = (os.environ.get("VU_IOS_ON_DEVICE") == "1") or (
    not IS_WINDOWS and ("a-shell" in os.path.expanduser("~").lower() or os.path.isdir(os.path.expanduser("~/Documents/VuDownloads")))
)
CLOUD_MODE = (not IS_IOS_ON_DEVICE) and (
    (not IS_WINDOWS) or bool(os.environ.get("PORT")) or bool(os.environ.get("SPACE_ID"))
)
PWA_PORT = int(os.environ.get("PORT", 7788))
PWA_HTTPS_PORT = 7789
BRIDGE_PORTS = [6886, 6887, 6888]
PWA_DIR = os.path.dirname(os.path.abspath(__file__))
PERSISTENT_TEMP = r"D:\kenthoinach\iphone_pwa\temp"
SSD_TEMP = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Temp", "vu_iphone_dl")


def _select_temp_dir():
    if IS_IOS_ON_DEVICE:
        return os.path.expanduser("~/Documents/VuDownloads")
    if CLOUD_MODE or not IS_WINDOWS:
        return os.path.join(PWA_DIR, "temp")
    try:
        os.makedirs(SSD_TEMP, exist_ok=True)
        if shutil.disk_usage(SSD_TEMP).free >= 10 * (1024 ** 3):
            return SSD_TEMP
    except Exception:
        pass
    return PERSISTENT_TEMP if os.path.isdir(r"D:\kenthoinach\iphone_pwa") else os.path.join(PWA_DIR, "temp")


TEMP_DIR = _select_temp_dir()
COOKIES_DIR = (
    os.path.join(PWA_DIR, "temp")
    if IS_IOS_ON_DEVICE
    else (PERSISTENT_TEMP if (IS_WINDOWS and os.path.isdir(r"D:\kenthoinach\iphone_pwa")) else TEMP_DIR)
)
os.makedirs(TEMP_DIR, exist_ok=True)
os.makedirs(COOKIES_DIR, exist_ok=True)
COOKIES_FILE = os.path.join(COOKIES_DIR, "yt_cookies.txt")
DESKTOP_DIR = os.path.expanduser(r"~\Desktop") if IS_WINDOWS else TEMP_DIR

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
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".srt": "text/plain; charset=utf-8",
    ".vtt": "text/vtt; charset=utf-8",
    ".ass": "text/plain; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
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


def _ytdlp_cmd():
    if IS_IOS_ON_DEVICE:
        ios_nightly = os.path.join(PWA_DIR, "yt-dlp")
        if os.path.isfile(ios_nightly):
            return [sys.executable, ios_nightly]
    p = shutil.which("yt-dlp")
    if p and not IS_IOS_ON_DEVICE:
        return [p]
    if IS_WINDOWS:
        exe = _find_ytdlp_exe()
        if exe != "yt-dlp":
            return [exe]
    try:
        import importlib.util
        if importlib.util.find_spec("yt_dlp") is not None:
            return [sys.executable, "-m", "yt_dlp"]
    except Exception:
        pass
    return [p or "yt-dlp"]


def _has_curl_cffi():
    if IS_WINDOWS:
        return True
    try:
        import importlib.util
        return importlib.util.find_spec("curl_cffi") is not None
    except Exception:
        return False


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


def _find_aria2_exe():
    return shutil.which("aria2c")


def _clean_and_resolve_url(raw_input):
    """Extract clean URL from mobile share texts and resolve Douyin short links."""
    if not raw_input:
        return ""
    m = re.search(r'(https?://[^\s]+)', str(raw_input).strip())
    if not m:
        return str(raw_input).strip()
    url = m.group(1).rstrip('/?,.;:!)]}“’”"\'')
    if "v.douyin.com" in url.lower():
        try:
            req = urllib.request.Request(
                url,
                headers={'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)'}
            )
            class _NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None
            opener = urllib.request.build_opener(_NoRedirect)
            try:
                opener.open(req, timeout=5)
            except urllib.error.HTTPError as e:
                if e.code in (301, 302, 303, 307, 308):
                    loc = e.headers.get('Location')
                    if loc:
                        url = loc
        except Exception:
            pass
    if "douyin" in url.lower() or "iesdouyin" in url.lower():
        vm = re.search(r'/(?:video|note|share/video)/(\d+)', url) or re.search(r'modal_id=(\d+)', url)
        if vm:
            return f"https://www.douyin.com/video/{vm.group(1)}"
    return url


def _normalize_cookies_to_netscape(raw_text):
    """Accept Netscape .txt OR Cookie-Editor JSON and return valid Netscape format."""
    txt = (raw_text or "").strip()
    if not txt:
        return ""
    if txt.startswith("{") or txt.startswith("["):
        try:
            obj = json.loads(txt)
            items = obj.get("cookies", []) if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
            lines = ["# Netscape HTTP Cookie File", "# Converted automatically by VU DOWNLOADER FINAL", ""]
            for c in items:
                if not isinstance(c, dict):
                    continue
                name = str(c.get("name") or "").strip()
                if not name:
                    continue
                domain = str(c.get("domain") or ".youtube.com").strip()
                flag = "TRUE" if domain.startswith(".") else "FALSE"
                cpath = str(c.get("path") or "/").strip()
                secure = "TRUE" if c.get("secure") else "FALSE"
                exp_raw = c.get("expirationDate") if c.get("expirationDate") is not None else c.get("expiry", 0)
                try:
                    exp = int(float(exp_raw or 0))
                except Exception:
                    exp = 0
                val = str(c.get("value") or "").replace("\r", "").replace("\n", "")
                lines.append(f"{domain}\t{flag}\t{cpath}\t{secure}\t{exp}\t{name}\t{val}")
            if len(lines) > 3:
                return "\n".join(lines) + "\n"
        except Exception:
            pass
    return txt + "\n"


def _bootstrap_env_cookies():
    b64 = (os.environ.get("YT_COOKIES_B64") or "").strip()
    if not b64:
        return
    try:
        raw = base64.b64decode(b64).decode("utf-8", errors="ignore")
        norm = _normalize_cookies_to_netscape(raw)
        if norm and len(norm) >= 20:
            with open(COOKIES_FILE, "w", encoding="utf-8") as f:
                f.write(norm)
    except Exception:
        pass


def _get_valid_cookies_file():
    cookies_file = COOKIES_FILE
    if not os.path.isfile(cookies_file) or os.path.getsize(cookies_file) < 20:
        _bootstrap_env_cookies()
    if not os.path.isfile(cookies_file) or os.path.getsize(cookies_file) < 20:
        return None
    try:
        with open(cookies_file, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        if raw.lstrip().startswith(("{", "[")):
            norm = _normalize_cookies_to_netscape(raw)
            with open(cookies_file, "w", encoding="utf-8") as f:
                f.write(norm)
    except Exception:
        pass
    return cookies_file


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


def _cleanup_old_temp_files(max_age_sec=14400):
    if IS_IOS_ON_DEVICE:
        return
    use_ssd_temp = (IS_WINDOWS and not CLOUD_MODE and os.path.normcase(TEMP_DIR) == os.path.normcase(SSD_TEMP))
    if not CLOUD_MODE and not use_ssd_temp:
        return
    age_limit = 1800 if CLOUD_MODE else 7200
    now = time.time()
    try:
        for p in glob.glob(os.path.join(TEMP_DIR, "*")):
            if os.path.basename(p) == "yt_cookies.txt":
                continue
            if os.path.isfile(p) and (now - os.path.getmtime(p)) > age_limit:
                try:
                    os.remove(p)
                except Exception:
                    pass
    except Exception:
        pass


def get_recent_downloaded_files(limit=12):
    extensions = ("*.mp4", "*.mov", "*.mp3", "*.m4a", "*.flac", "*.wav", "*.mkv", "*.webm", "*.srt", "*.vtt", "*.ass")
    sub_exts = (".srt", ".vtt", ".ass")
    found = []
    frag_re = re.compile(r"\.(f\d+|temp|part|ytdl)\.", re.I)
    search_dirs = [TEMP_DIR] if CLOUD_MODE else [TEMP_DIR, PERSISTENT_TEMP, DESKTOP_DIR, "D:\\"]
    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        for ext in extensions:
            for p in glob.glob(os.path.join(d, ext)):
                basename = os.path.basename(p)
                if frag_re.search(basename) or basename.endswith((".part", ".ytdl", ".temp.mp4")):
                    continue
                if "_burn." in basename or "_ioscompat." in basename:
                    continue
                try:
                    st = os.stat(p)
                    min_size = 50 if basename.lower().endswith(sub_exts) else 10240
                    if st.st_size < min_size:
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


def _probe_via_ffmpeg_stderr(filepath):
    """Fallback media inspector using `ffmpeg -i` when ffprobe is unavailable (e.g. iOS a-Shell)."""
    ffmpeg_exe = _get_ffmpeg_exe()
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    v_codec, a_codec, w_px, h_px, dur, a_streams = "", "", 0, 0, 0.0, []
    try:
        res = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-i", filepath],
            capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace", creationflags=creationflags
        )
        txt = (res.stderr or "") + "\n" + (res.stdout or "")
        dm = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
        if dm:
            dur = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3))
        vm = re.search(r"Stream #\d+:\d+[^:]*:\s*Video:\s*([A-Za-z0-9_]+)(?:\s*\(([^)]+)\))?.*?,\s*(\d{2,5})x(\d{2,5})", txt)
        if vm:
            vc = vm.group(1).lower()
            v_codec = "hevc_retag" if (vc == "hevc" and "hev1" in txt.lower() and "hvc1" not in txt.lower()) else vc
            w_px, h_px = int(vm.group(3)), int(vm.group(4))
        for am in re.finditer(r"Stream #\d+:\d+(?:\(([a-zA-Z-]+)\))?[^:]*:\s*Audio:\s*([A-Za-z0-9_]+)(.*)", txt):
            lg = (am.group(1) or "").lower()
            ac = am.group(2).lower()
            rest = am.group(3) or ""
            if not a_codec:
                a_codec = ac
            a_streams.append({"codec": ac, "lang": lg, "title": "", "default": 1 if "(default)" in rest else 0})
    except Exception:
        pass
    return v_codec, a_codec, w_px, h_px, dur, a_streams


def _mp4_has_clean_faststart(filepath):
    """Return True if an MP4 has its moov atom at the start and is not a fragmented DASH (moof) file."""
    try:
        with open(filepath, "rb") as f:
            head = f.read(128)
        return (b"ftyp" in head[:32]) and (b"moov" in head) and (b"moof" not in head)
    except Exception:
        return False


def _parse_hms_duration(val):
    m = re.match(r"^\s*(\d+):(\d+):(\d+(?:\.\d+)?)", str(val or ""))
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return 0.0


def _probe_media_info(filepath):
    """Return (video_codec, audio_codec, width, height, duration_sec) via ffprobe (or ffmpeg fallback)."""
    ffprobe_exe = _find_ffprobe_exe()
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    v_codec, a_codec, width, height, duration = "", "", 0, 0, 0.0
    try:
        res = subprocess.run(
            [ffprobe_exe, "-v", "error",
             "-show_entries", "format=duration:stream=codec_type,codec_name,codec_tag_string,pix_fmt,width,height:stream_tags=DURATION,duration",
             "-of", "json", filepath],
            capture_output=True, text=True, timeout=20, creationflags=creationflags
        )
        if res.returncode == 0:
            info = json.loads(res.stdout)
            try:
                duration = float((info.get("format") or {}).get("duration") or 0)
            except Exception:
                duration = 0.0
            for s in info.get("streams", []):
                if duration <= 0.0:
                    tags = s.get("tags") or {}
                    for tk in ("DURATION", "duration"):
                        if tags.get(tk):
                            duration = max(duration, _parse_hms_duration(tags.get(tk)))
                if s.get("codec_type") == "video" and not v_codec:
                    v_codec = (s.get("codec_name") or "").lower()
                    v_tag = (s.get("codec_tag_string") or "").lower()
                    pix = (s.get("pix_fmt") or "").lower()
                    if v_codec == "hevc" and v_tag and v_tag != "hvc1":
                        v_codec = "hevc_retag"
                    elif v_codec == "h264" and pix and pix not in ("yuv420p", "yuvj420p", "nv12"):
                        v_codec = "h264_reencode"
                    width = int(s.get("width") or 0)
                    height = int(s.get("height") or 0)
                elif s.get("codec_type") == "audio" and not a_codec:
                    a_codec = (s.get("codec_name") or "").lower()
    except Exception:
        pass
    if (not v_codec) or duration <= 0.0:
        vc2, ac2, w2, h2, d2, _ = _probe_via_ffmpeg_stderr(filepath)
        if vc2 or not v_codec:
            return vc2 or v_codec, ac2 or a_codec, w2 or width, h2 or height, d2 or duration
        duration = d2 or duration
    return v_codec, a_codec, width, height, duration


def _probe_codecs(filepath):
    v_codec, a_codec, _, _, _ = _probe_media_info(filepath)
    return v_codec, a_codec


_HW_ENCODER_CACHE = None


def _detect_hw_encoders(ffmpeg_exe):
    """Detect fastest available hardware H.264 & HEVC encoders and hwaccel on this host."""
    global _HW_ENCODER_CACHE
    if _HW_ENCODER_CACHE is not None:
        return _HW_ENCODER_CACHE
    if CLOUD_MODE or (sys.platform != "win32" and not IS_IOS_ON_DEVICE and sys.platform != "darwin"):
        _HW_ENCODER_CACHE = {"h264": "libx264", "hevc": None, "hwaccel": None}
        return _HW_ENCODER_CACHE
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    found_h264 = "libx264"
    found_hevc = None
    found_hwaccel = None

    if sys.platform == "win32":
        h264_candidates = [
            ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p2", "-cq", "21"], "cuda"),
            ("h264_amf", ["-c:v", "h264_amf", "-quality", "speed", "-rc", "vbr_peak", "-b:v", "4M"], "d3d11va"),
            ("h264_qsv", ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "21"], "d3d11va"),
        ]
        hevc_candidates = [
            ("hevc_nvenc", ["-c:v", "hevc_nvenc", "-preset", "p2", "-cq", "23"]),
            ("hevc_amf", ["-c:v", "hevc_amf", "-quality", "speed", "-rc", "vbr_peak", "-b:v", "4M"]),
            ("hevc_qsv", ["-c:v", "hevc_qsv", "-preset", "veryfast", "-global_quality", "23"]),
        ]
    else:
        # iOS (a-Shell) / macOS Apple Silicon Media Engine via VideoToolbox
        h264_candidates = [
            ("h264_videotoolbox", ["-c:v", "h264_videotoolbox", "-b:v", "4M"], None),
        ]
        hevc_candidates = [
            ("hevc_videotoolbox", ["-c:v", "hevc_videotoolbox", "-b:v", "6M"]),
        ]

    for name, flags, hwacc in h264_candidates:
        try:
            r = subprocess.run(
                [ffmpeg_exe, "-y", "-f", "lavfi", "-i", "testsrc=duration=0.2:size=640x360:rate=24",
                 *flags, "-f", "null", "-"],
                capture_output=True, text=True, timeout=8, creationflags=creationflags
            )
            if r.returncode == 0:
                found_h264 = name
                found_hwaccel = hwacc
                break
        except Exception:
            continue

    for name, flags in hevc_candidates:
        try:
            r = subprocess.run(
                [ffmpeg_exe, "-y", "-f", "lavfi", "-i", "testsrc=duration=0.2:size=640x360:rate=24",
                 *flags, "-f", "null", "-"],
                capture_output=True, text=True, timeout=8, creationflags=creationflags
            )
            if r.returncode == 0:
                found_hevc = name
                break
        except Exception:
            continue

    _HW_ENCODER_CACHE = {"h264": found_h264, "hevc": found_hevc, "hwaccel": found_hwaccel}
    return _HW_ENCODER_CACHE


def _probe_fps(filepath):
    """Best-effort frame rate probe (used to pick HEVC Main@L5.1 for 4K60 on AMD AMF)."""
    ffprobe_exe = _find_ffprobe_exe()
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            [ffprobe_exe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of", "json", filepath],
            capture_output=True, text=True, timeout=10, creationflags=creationflags
        )
        if r.returncode == 0:
            for st in json.loads(r.stdout).get("streams", []):
                for key in ("avg_frame_rate", "r_frame_rate"):
                    val = str(st.get(key) or "")
                    if "/" in val:
                        num, den = val.split("/", 1)
                        if float(den) > 0:
                            return float(num) / float(den)
    except Exception:
        pass
    return 0.0


def _detect_hw_encoder(ffmpeg_exe):
    return _detect_hw_encoders(ffmpeg_exe)["h264"]


def _get_vcodec_flags(ffmpeg_exe, width=0, height=0, zero_copy=False, fps=0.0):
    caps = _detect_hw_encoders(ffmpeg_exe)
    pixels = max(1, (width or 1920) * (height or 1080))
    is_uhd = pixels > (1920 * 1080 * 1.15)  # >1080p (2K / 2560p / 4K / 8K)
    pix_flags = [] if zero_copy else ["-pix_fmt", "yuv420p"]

    if pixels >= 3840 * 2160 * 0.7:
        bv, maxr = "14M", "22M"
    elif pixels >= 2560 * 1440 * 0.7:
        bv, maxr = "9M", "14M"
    elif pixels >= 1920 * 1080 * 0.7:
        bv, maxr = "5M", "8M"
    else:
        bv, maxr = "2500k", "4M"

    # On AMD GPUs up to 4K 30fps, prefer h264_amf (avc1 High L5.1); for 4K 60fps (>35fps) or >4K/NVENC/QSV/VT,
    # use hardware HEVC Main@L5.1 (hvc1) since Apple Photos hardware-decodes 4K60 HEVC cleanly.
    amf_30fps_ok = (caps["hevc"] == "hevc_amf" and pixels <= 3840 * 2160 * 1.05 and caps["h264"] == "h264_amf" and (fps or 0) <= 35)
    use_hw_hevc = is_uhd and caps["hevc"] and not amf_30fps_ok
    if use_hw_hevc:
        hevc = caps["hevc"]
        if hevc == "hevc_nvenc":
            return ["-c:v", "hevc_nvenc", "-preset", "p2", "-rc", "vbr", "-b:v", bv, "-maxrate", maxr, *pix_flags, "-tag:v", "hvc1"]
        if hevc == "hevc_amf":
            return ["-c:v", "hevc_amf", "-quality", "speed", "-rc", "vbr_peak", "-profile", "main", "-profile_tier", "main", "-level", "5.1", "-header_insertion_mode", "gop", "-aud", "1", "-b:v", bv, "-maxrate", maxr, *pix_flags, "-tag:v", "hvc1"]
        if hevc == "hevc_qsv":
            return ["-c:v", "hevc_qsv", "-preset", "veryfast", "-b:v", bv, "-maxrate", maxr, *pix_flags, "-tag:v", "hvc1"]
        if hevc == "hevc_videotoolbox":
            return ["-c:v", "hevc_videotoolbox", "-b:v", bv, "-maxrate", maxr, "-tag:v", "hvc1"]

    enc = caps["h264"]
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p2", "-rc", "vbr", "-b:v", bv, "-maxrate", maxr, *pix_flags, "-tag:v", "avc1"]
    if enc == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "speed", "-rc", "vbr_peak", "-profile:v", "high", "-level", "5.1", "-b:v", bv, "-maxrate", maxr, *pix_flags, "-tag:v", "avc1"]
    if enc == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-b:v", bv, "-maxrate", maxr, *pix_flags, "-tag:v", "avc1"]
    if enc == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", bv, "-maxrate", maxr, "-tag:v", "avc1"]
    if CLOUD_MODE:
        lvl = "5.1" if is_uhd else "4.1"
        cloud_maxr = "10M" if is_uhd else "5M"
        cloud_buf = "20M" if is_uhd else "10M"
        return [
            "-threads", "0", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "fastdecode",
            "-crf", "24", "-maxrate", cloud_maxr, "-bufsize", cloud_buf,
            "-profile:v", "high", "-level", lvl, "-pix_fmt", "yuv420p", "-tag:v", "avc1",
        ]
    lvl = "5.1" if is_uhd else "4.1"
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-profile:v", "high", "-level", lvl, "-pix_fmt", "yuv420p", "-tag:v", "avc1"]


def _run_ffmpeg_with_progress(cmd, cwd, duration_sec, job, label):
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    full_cmd = [cmd[0], "-loglevel", "error", "-stats_period", "0.5", "-progress", "pipe:1", "-nostats"] + cmd[1:]
    proc = subprocess.Popen(
        full_cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=creationflags
    )
    out_candidate = ""
    if cmd and cmd[-1] and not cmd[-1].startswith("-"):
        out_candidate = cmd[-1] if os.path.isabs(cmd[-1]) else os.path.join(cwd, cmd[-1])
    last_activity = [time.time()]
    last_out_size = [-1]
    last_us = [-1]
    stalled = [False]
    stop_evt = threading.Event()
    stall_limit = 120.0 if IS_IOS_ON_DEVICE else 600.0
    max_wall = 21600.0 if IS_IOS_ON_DEVICE else 7200.0
    started_at = time.time()

    def _watch_progress():
        while not stop_evt.wait(2.0):
            if proc.poll() is not None:
                return
            now = time.time()
            if out_candidate and os.path.isfile(out_candidate):
                try:
                    sz = os.path.getsize(out_candidate)
                    if sz > last_out_size[0]:
                        last_out_size[0] = sz
                        last_activity[0] = now
                except OSError:
                    pass
            if (now - last_activity[0] > stall_limit) or (now - started_at > max_wall):
                stalled[0] = True
                try:
                    proc.kill()
                except OSError:
                    pass
                return

    watcher = threading.Thread(target=_watch_progress, daemon=True)
    watcher.start()
    diagnostics = []
    try:
        for line in proc.stdout:
            line = line.strip()
            if line and not re.match(r"^\w+\s*=", line):
                diagnostics[:] = [*diagnostics[-3:], line[:300]]
            if line.startswith("out_time_us=") and job:
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                if us > last_us[0]:
                    last_us[0] = us
                    last_activity[0] = time.time()
                elapsed = max(0.1, time.time() - started_at)
                if duration_sec > 0:
                    pct = min(99, max(1, int((us / (duration_sec * 1_000_000.0)) * 100)))
                    job["status"] = "converting"
                    if us > 500_000 and elapsed > 1.0:
                        speed_x = (us / 1_000_000.0) / elapsed
                        rem_s = max(0, int((duration_sec - us / 1_000_000.0) / max(speed_x, 0.01)))
                        eta_s = f"{rem_s // 60}m{rem_s % 60:02d}s"
                        job["speed"] = f"{speed_x:.2f}x"
                        job["eta"] = eta_s
                        job["progress"] = f"{label} ({pct}% · {speed_x:.2f}x · con {eta_s})"
                    else:
                        job["progress"] = f"{label} ({pct}%)"
                elif us > 0:
                    sec = int(us / 1_000_000)
                    job["status"] = "converting"
                    job["progress"] = f"{label} ({sec // 60:02d}:{sec % 60:02d})"
        rc = proc.wait()
        if stalled[0]:
            diagnostics.append(f"Tự hủy do quá chậm/treo ({int(stall_limit)}s không tiến triển)")
            rc = rc or 124
        if rc and job is not None and IS_IOS_ON_DEVICE:
            encoder = cmd[cmd.index("-c:v") + 1] if "-c:v" in cmd else "ffmpeg"
            detail = " | ".join(diagnostics) or f"FFmpeg thoát với mã {rc}"
            job.setdefault("conversion_errors", []).append(f"{encoder}: {detail}")
        return rc
    finally:
        stop_evt.set()


def _get_ffmpeg_exe():
    ffdir = _find_ffmpeg_dir()
    ffmpeg_bin = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    return shutil.which("ffmpeg") or (os.path.join(ffdir, ffmpeg_bin) if ffdir else ffmpeg_bin)


def _burn_hardsub_into_mp4(filepath, sub_path, job_id, job=None):
    """Burn subtitles permanently into MP4 video frames using GPU acceleration when available."""
    if not (os.path.isfile(filepath) and sub_path and os.path.isfile(sub_path)):
        return filepath
    ffmpeg_exe = _get_ffmpeg_exe()
    work_dir = os.path.dirname(filepath)
    sub_ext = os.path.splitext(sub_path)[1].lower() or ".srt"
    safe_sub = f"vu_{job_id}_burn{sub_ext}"
    safe_sub_path = os.path.join(work_dir, safe_sub)
    base_no_ext = os.path.splitext(filepath)[0]
    tmp_out = base_no_ext + "_hardsub.mp4"
    final_mp4 = base_no_ext + ".mp4"
    _, a_codec, w_px, h_px, duration_sec = _probe_media_info(filepath)
    src_size = os.path.getsize(filepath)
    mov_flags = ["-movflags", "+faststart"] if src_size <= 314572800 else []
    try:
        shutil.copyfile(sub_path, safe_sub_path)
        if job:
            job["status"] = "converting"
            job["progress"] = "Đang chép cứng phụ đề vào video..."
        vf = f"subtitles='{safe_sub}'" if sub_ext == ".ass" else f"subtitles='{safe_sub}':force_style='FontSize=18,Outline=2'"
        v_flags = _get_vcodec_flags(ffmpeg_exe, width=w_px, height=h_px, zero_copy=False)
        a_flags = ["-c:a", "copy"] if a_codec in ("aac", "alac", "mp3") else ["-c:a", "aac", "-b:a", "256k"]
        hw_in = ["-hwaccel", "auto"] if (not CLOUD_MODE and sys.platform == "win32") else []
        cmd = [
            ffmpeg_exe, "-y", *hw_in, "-i", os.path.basename(filepath),
            "-map", "0:v:0", "-map", "0:a?",
            "-vf", vf, *v_flags, *a_flags, *mov_flags,
            os.path.basename(tmp_out)
        ]
        rc = _run_ffmpeg_with_progress(cmd, work_dir, duration_sec, job, "Đang chép cứng phụ đề")
        if rc == 0 and os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 10000:
            if os.path.isfile(filepath):
                os.remove(filepath)
            if os.path.isfile(final_mp4) and final_mp4 != tmp_out:
                os.remove(final_mp4)
            os.rename(tmp_out, final_mp4)
            return final_mp4
    except Exception:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except Exception:
                pass
    finally:
        if os.path.exists(safe_sub_path):
            try:
                os.remove(safe_sub_path)
            except Exception:
                pass
    return filepath


def _probe_audio_streams(filepath):
    """Return list of dicts [{codec, lang, default}] for all audio streams."""
    ffprobe_exe = _find_ffprobe_exe()
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    streams = []
    try:
        res = subprocess.run(
            [ffprobe_exe, "-v", "error", "-select_streams", "a",
             "-show_entries", "stream=codec_name:stream_disposition=default:stream_tags=language,title",
             "-of", "json", filepath],
            capture_output=True, text=True, timeout=15, creationflags=creationflags
        )
        if res.returncode == 0:
            info = json.loads(res.stdout)
            for s in info.get("streams", []):
                tags = s.get("tags") or {}
                disp = s.get("disposition") or {}
                streams.append({
                    "codec": (s.get("codec_name") or "").lower(),
                    "lang": (tags.get("language") or "").lower(),
                    "title": (tags.get("title") or "").strip(),
                    "default": int(disp.get("default") or 0),
                })
    except Exception:
        pass
    if not streams:
        _, _, _, _, _, streams = _probe_via_ffmpeg_stderr(filepath)
    return streams


def _iphone_playable_video(codec, width, height):
    return (
        codec in ("h264", "hevc")
        and 0 < min(width, height) <= 2160
        and max(width, height) <= 3840
    )


def _ios_native_video_flags(ffmpeg_exe, width, height):
    """Build prioritized Apple iOS FFmpeg encoder flag sets (VideoToolbox fast-path -> software fallback)."""
    try:
        info = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-encoders"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=12,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    available = set(re.findall(r"(?m)^\s*V[.A-Z]{5}\s+(\S+)", info.stdout + "\n" + info.stderr))
    pixels = width * height
    bitrate = "12M" if pixels >= 5_800_000 else "9M" if pixels >= 2_600_000 else "5M"
    maxr = "18M" if pixels >= 5_800_000 else "14M" if pixels >= 2_600_000 else "8M"
    flags = []
    if "hevc_videotoolbox" in available:
        flags.append(["-c:v", "hevc_videotoolbox", "-prio_speed", "1", "-realtime", "1", "-b:v", bitrate, "-maxrate", maxr, "-tag:v", "hvc1"])
        flags.append(["-c:v", "hevc_videotoolbox", "-b:v", bitrate, "-pix_fmt", "yuv420p", "-tag:v", "hvc1"])
    if "h264_videotoolbox" in available:
        flags.append(["-c:v", "h264_videotoolbox", "-prio_speed", "1", "-b:v", bitrate, "-maxrate", maxr, "-tag:v", "avc1"])
        flags.append(["-c:v", "h264_videotoolbox", "-b:v", bitrate, "-pix_fmt", "yuv420p", "-tag:v", "avc1"])
    if "libx264" in available:
        lvl = "5.1" if pixels > (1920 * 1080 * 1.15) else "4.1"
        flags.append(["-c:v", "libx264", "-preset", "ultrafast", "-tune", "fastdecode", "-crf", "22", "-profile:v", "high", "-level", lvl, "-pix_fmt", "yuv420p", "-tag:v", "avc1"])
    return flags


def _ios_benchmark_rank_flags(ffmpeg_exe, filepath, candidates, job=None):
    """Test first working hardware VideoToolbox encoder with 1 minimal probe to avoid iOS Jetsam memory buildup."""
    if not candidates or not os.path.isfile(filepath):
        return candidates
    if len(candidates) == 1:
        opt0 = candidates[0]
        if job is not None and "-c:v" in opt0:
            job["ios_encoder"] = opt0[opt0.index("-c:v") + 1]
        return candidates
    work_dir = os.path.dirname(filepath)
    bench_mp4 = os.path.join(work_dir, f"_bench_{os.getpid()}.mp4")
    if job is not None:
        job["status"] = "converting"
        job["progress"] = "Đang kiểm tra VideoToolbox trên iPhone (1s)..."
    timed = []
    try:
        for idx, opt in enumerate(candidates):
            if os.path.isfile(bench_mp4):
                os.remove(bench_mp4)
            cmd = [
                ffmpeg_exe, "-y", "-threads", "2", "-ss", "0", "-t", "1",
                "-i", os.path.basename(filepath), "-an", "-sn", *opt, "-f", "mp4", os.path.basename(bench_mp4),
            ]
            t0 = time.time()
            try:
                r = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, timeout=25)
                dt = time.time() - t0
                if r.returncode == 0 and os.path.isfile(bench_mp4) and os.path.getsize(bench_mp4) > 1024:
                    enc_name = opt[opt.index("-c:v") + 1] if "-c:v" in opt else "enc"
                    is_vt = "videotoolbox" in enc_name
                    timed.append((0 if is_vt else 1, dt, enc_name, opt))
                    # On iOS a-Shell, stop immediately once a hardware VideoToolbox encoder passes to prevent in-process memory leaks
                    if IS_IOS_ON_DEVICE and is_vt:
                        remaining = [c for c in candidates[idx + 1:] if c != opt]
                        for r_opt in remaining:
                            timed.append((2, 99.0, "", r_opt))
                        break
            except Exception:
                continue
    finally:
        if os.path.isfile(bench_mp4):
            try:
                os.remove(bench_mp4)
            except OSError:
                pass
        gc.collect()
    if not timed:
        return candidates
    timed.sort(key=lambda x: (x[0], x[1]))
    if job is not None:
        _, best_dt, best_enc, _ = timed[0]
        if best_enc:
            job["ios_encoder"] = best_enc
            job["ios_bench_speed"] = round(1.0 / max(best_dt, 0.05), 2)
    return [x[3] for x in timed]


def _ensure_iphone_camera_roll_mp4(
    filepath, sub_path=None, embed_sub=False, job=None, audio_mode="dual", native_video=False, allow_uhd_transcode=False,
):
    """Prepare an MP4 while preserving audio and subtitle tracks."""
    ffmpeg_exe = _get_ffmpeg_exe()
    v_codec, a_codec, w_px, h_px, duration_sec = _probe_media_info(filepath)
    audio_streams = _probe_audio_streams(filepath)
    needs_resize = native_video and (min(w_px, h_px) > 2160 or max(w_px, h_px) > 3840)
    vp9_or_av1 = v_codec in ("vp9", "av1", "av01")
    is_uhd = ((w_px or 0) * (h_px or 0)) > (1920 * 1080 * 1.15)
    src_bytes = os.path.getsize(filepath) if os.path.isfile(filepath) else 0
    v_fps = _probe_fps(filepath) if (is_uhd and vp9_or_av1 and not IS_IOS_ON_DEVICE and not CLOUD_MODE) else 0.0
    # On iPhone, allow 4K/2K VideoToolbox transcoding when user explicitly chose Best Quality 4K Camera Roll (allow_uhd_transcode=True).
    fast_original = IS_IOS_ON_DEVICE and vp9_or_av1 and (
        (not native_video)
        or (is_uhd and (not allow_uhd_transcode) and (src_bytes > 125_000_000 or duration_sec > 180))
    )
    if not native_video and CLOUD_MODE and vp9_or_av1 and is_uhd and (src_bytes > 125_000_000 or duration_sec > 180):
        fast_original = True
    v_ok = (v_codec in ("h264", "hevc") and not needs_resize) or fast_original
    v_copy = v_ok or (v_codec == "hevc_retag" and not needs_resize)
    apple_audio = ("aac",) if native_video else ("aac", "alac", "mp3")
    a_ok = (not a_codec or a_codec in apple_audio) and all(
        s["codec"] in apple_audio for s in audio_streams
    )
    is_mp4 = filepath.lower().endswith(".mp4")

    if isinstance(sub_path, (list, tuple)):
        sub_list = [p for p in sub_path if p and os.path.isfile(p)][:5]
    elif sub_path and os.path.isfile(sub_path):
        sub_list = [sub_path]
    else:
        sub_list = []
    has_sub = bool(embed_sub and sub_list)
    # Crucial iOS fix: if >=2 audio tracks BOTH have default=1, iOS plays both voices simultaneously!
    multi_audio_conflict = len(audio_streams) >= 2 and sum(1 for s in audio_streams if s["default"]) != 1
    clean_mp4 = is_mp4 and (IS_IOS_ON_DEVICE or _mp4_has_clean_faststart(filepath))

    if clean_mp4 and v_ok and a_ok and not has_sub and not multi_audio_conflict:
        return filepath
    work_dir = os.path.dirname(filepath)
    base_no_ext = os.path.splitext(filepath)[0]
    tmp_out = base_no_ext + "_ioscompat.mp4"
    final_mp4 = base_no_ext + ".mp4"
    src_size = os.path.getsize(filepath) if os.path.isfile(filepath) else 0
    # Put moov atom at front (+faststart) up to 2.5GB on iOS and 4.0GB on PC/Cloud so Files/Photos open instantly!
    fs_limit = 2684354560 if IS_IOS_ON_DEVICE else 4294967296
    mov_flags = ["-movflags", "+faststart"] if src_size <= fs_limit else []

    if job:
        job["status"] = "converting"
        job["speed"] = ""
        job["eta"] = ""
        conv_lbl = "Đang chuẩn hóa MP4 cho iPhone..." if CLOUD_MODE else "Đang chuyển mã GPU siêu tốc..."
        job["progress"] = "Đang đóng gói MP4 siêu tốc (0s chuyển mã)..." if v_copy else conv_lbl

    def _build_ff_cmd(use_zero_copy=False, encoder_flags=None, include_subs=has_sub, extra_flags=()):
        hw_in = []
        if not v_copy and IS_IOS_ON_DEVICE:
            # Cap decoder frame threads to 2 on iPhone 8 (2GB RAM) so 4K VP9/AV1 DPB buffers don't trigger iOS Jetsam kills
            hw_in = ["-threads", "2"]
        elif not v_copy and CLOUD_MODE:
            hw_in = ["-threads", "0"]
        elif not v_copy and not CLOUD_MODE and sys.platform == "win32":
            caps = _detect_hw_encoders(ffmpeg_exe)
            if use_zero_copy and caps["hwaccel"] == "d3d11va":
                hw_in = ["-hwaccel", "d3d11va", "-hwaccel_output_format", "d3d11"]
            elif use_zero_copy and caps["hwaccel"] == "cuda":
                hw_in = ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
            else:
                hw_in = ["-hwaccel", "auto"]

        c = [ffmpeg_exe, "-y", *hw_in, "-i", os.path.basename(filepath)]
        if include_subs:
            for sp in sub_list:
                c.extend(["-i", os.path.basename(sp)])
            c.extend(["-map", "0:v:0", "-map", "0:a?"])
            for si in range(len(sub_list)):
                c.extend(["-map", f"{si + 1}:0"])
        else:
            c.extend(["-map", "0:v:0", "-map", "0:a?"])
            if native_video and is_mp4:
                c.extend(["-map", "0:s?", "-c:s", "copy"])

        if v_copy:
            c.extend(["-c:v", "copy"])
            if v_codec in ("hevc", "hevc_retag"):
                c.extend(["-tag:v", "hvc1"])
        else:
            if needs_resize:
                bounds = "2160:3840" if h_px > w_px else "3840:2160"
                c.extend(["-vf", f"scale={bounds}:force_original_aspect_ratio=decrease:force_divisible_by=2"])
            flags = list(encoder_flags) if encoder_flags is not None else _get_vcodec_flags(
                ffmpeg_exe, width=w_px, height=h_px, zero_copy=use_zero_copy, fps=v_fps
            )
            if native_video and "-pix_fmt" not in flags and "videotoolbox" not in " ".join(flags):
                flags.extend(["-pix_fmt", "yuv420p"])
            c.extend(flags)

        if a_codec or audio_streams:
            if a_ok:
                c.extend(["-c:a", "copy"])
            else:
                c.extend(["-c:a", "aac", "-b:a", "256k"])
            # Force mutually-exclusive alternate_group=1 on iOS: ONLY track 0 default/enabled, track 1+ disabled!
            if len(audio_streams) >= 2:
                for idx, st in enumerate(audio_streams):
                    c.extend([f"-disposition:a:{idx}", "default" if idx == 0 else "0"])
                    lang = st.get("lang") or ""
                    if lang.startswith("vi") or (audio_mode == "dual" and idx == 0 and lang in ("", "und")):
                        c.extend([f"-metadata:s:a:{idx}", "language=vie", f"-metadata:s:a:{idx}", "title=Tiếng Việt", f"-metadata:s:a:{idx}", "handler_name=Tiếng Việt"])
                    elif lang.startswith("en") or (audio_mode == "dual" and idx == 1 and lang in ("", "und")):
                        c.extend([f"-metadata:s:a:{idx}", "language=eng", f"-metadata:s:a:{idx}", "title=Âm thanh gốc (EN)", f"-metadata:s:a:{idx}", "handler_name=Âm thanh gốc (EN)"])
                    elif not st.get("title"):
                        lbl = "Âm thanh chính" if idx == 0 else f"Âm thanh phụ {idx + 1}"
                        c.extend([f"-metadata:s:a:{idx}", f"title={lbl}", f"-metadata:s:a:{idx}", f"handler_name={lbl}"])

        if include_subs:
            c.extend(["-c:s", "mov_text"])
            for si, sp in enumerate(sub_list):
                c.extend([f"-disposition:s:{si}", "default" if si == 0 else "0"])
                sub_low = os.path.basename(sp).lower()
                if any(t in sub_low for t in (".vi.", ".vi-", "_vi.")):
                    c.extend([f"-metadata:s:s:{si}", "language=vie", f"-metadata:s:s:{si}", "title=Tiếng Việt", f"-metadata:s:s:{si}", "handler_name=Tiếng Việt"])
                elif any(t in sub_low for t in (".en.", ".en-", "_en.")):
                    c.extend([f"-metadata:s:s:{si}", "language=eng", f"-metadata:s:s:{si}", "title=English", f"-metadata:s:s:{si}", "handler_name=English"])
                elif any(t in sub_low for t in (".zh", "_zh")):
                    c.extend([f"-metadata:s:s:{si}", "language=chi", f"-metadata:s:s:{si}", "title=中文"])
                elif any(t in sub_low for t in (".ja.", ".ja-", "_ja.")):
                    c.extend([f"-metadata:s:s:{si}", "language=jpn", f"-metadata:s:s:{si}", "title=日本語"])
                elif any(t in sub_low for t in (".ko.", ".ko-", "_ko.")):
                    c.extend([f"-metadata:s:s:{si}", "language=kor", f"-metadata:s:s:{si}", "title=한국어"])

        mux_q = "1024" if IS_IOS_ON_DEVICE else "4096"
        c.extend([*extra_flags, *mov_flags, "-max_muxing_queue_size", mux_q, os.path.basename(tmp_out)])
        return c

    try:
        label = "Đang đóng gói MP4 siêu tốc" if v_copy else ("Đang chuẩn hóa MP4 cho iPhone" if CLOUD_MODE else "Đang chuyển mã GPU siêu tốc")
        if native_video and not v_copy and IS_IOS_ON_DEVICE:
            flags = _ios_native_video_flags(ffmpeg_exe, w_px, h_px)
            if is_uhd:
                flags = _ios_benchmark_rank_flags(ffmpeg_exe, filepath, flags, job=job)
            commands = [_build_ff_cmd(encoder_flags=opt) for opt in flags]
            if has_sub:
                commands.extend([_build_ff_cmd(encoder_flags=opt, include_subs=False) for opt in flags])
            best_enc_lbl = (job or {}).get("ios_encoder") or "VideoToolbox"
            label = f"Đang chuyển mã 4K -> Gallery ({best_enc_lbl})" if is_uhd else "Đang chuyển sang định dạng Kho Ảnh"
            if not commands and job is not None:
                job.setdefault("conversion_errors", []).append("FFmpeg không có bộ mã hóa H.264/HEVC khả dụng.")
        else:
            can_zero_copy = not v_copy and not CLOUD_MODE and sys.platform == "win32" and bool(
                _detect_hw_encoders(ffmpeg_exe)["hwaccel"]
            )
            commands = [_build_ff_cmd(use_zero_copy=can_zero_copy)]
            if can_zero_copy:
                commands.append(_build_ff_cmd())
            if has_sub:
                commands.append(_build_ff_cmd(include_subs=False))
            if v_copy and vp9_or_av1:
                commands.append(_build_ff_cmd(include_subs=False, extra_flags=("-strict", "unofficial")))

        for command in commands:
            # A previous encoder may have left an unfinished MP4. Start each attempt clean.
            if os.path.isfile(tmp_out):
                os.remove(tmp_out)
            if job is not None:
                job["progress"] = label
            rc = _run_ffmpeg_with_progress(command, work_dir, duration_sec, job, label)
            if rc != 0 or not os.path.isfile(tmp_out) or not os.path.getsize(tmp_out):
                continue
            out_codec, _, out_width, out_height, out_duration = _probe_media_info(tmp_out)
            usable = bool(out_codec and out_width and out_height and out_duration > 0)
            if native_video:
                usable = usable and _iphone_playable_video(out_codec, out_width, out_height)
            if not usable:
                if native_video and job is not None:
                    job.setdefault("conversion_errors", []).append("MP4 của bộ mã hóa không qua kiểm tra.")
                continue
            os.replace(tmp_out, final_mp4)
            if filepath != final_mp4:
                try:
                    os.remove(filepath)
                except OSError:
                    pass
            return final_mp4
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        if os.path.isfile(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass
    return filepath


def _sanitize_ios_filename(name):
    for bad, rep in (("：", " - "), ("｜", "-"), ("⧸", ""), ("／", ""), ("？", ""), ("＂", ""), ("＊", ""), ("＜", ""), ("＞", "")):
        name = name.replace(bad, rep)
    return re.sub(r"\s{2,}", " ", name).strip()


def _publish_phone_file(path, prefix, job_id):
    name = _sanitize_ios_filename(os.path.basename(path).removeprefix(prefix))
    dest = os.path.join(os.path.dirname(path), name)
    if path == dest:
        return path
    if IS_IOS_ON_DEVICE and os.path.exists(dest):
        stem, ext = os.path.splitext(dest)
        dest = f"{stem} ({job_id}){ext}"
    try:
        os.replace(path, dest)
        return dest
    except OSError:
        return path


def _native_source_selector(selector):
    avc_hevc = "[vcodec~='(?i)^(avc1|h264|hev1|hvc1|hevc|h265|bytevc1)'][width<=3840][height<=3840]"
    return selector.removesuffix("/b/best").replace("bv*", "bv*" + avc_hevc) + "/b" + avc_hevc


def _parse_ytdlp_progress(line, job):
    pct = re.search(r'(\d+\.?\d*)%', line)
    speed = re.search(r'(?:at|DL:)\s*([^\s\]]+)', line)
    eta = re.search(r'ETA[:\s]+([^\s\]]+)', line)
    if pct:
        job["progress"] = f"{float(pct.group(1)):.0f}%"
        if speed:
            job["speed"] = speed.group(1)
        if eta:
            job["eta"] = eta.group(1)
    elif "[Merger]" in line or "[ExtractAudio]" in line or "[EmbedSubtitle]" in line:
        job["status"] = "converting"
        job["speed"] = ""
        job["eta"] = ""
        job["progress"] = "Đang đóng gói chuẩn iPhone..."
    elif "[youtube]" in line or "Downloading webpage" in line or "Extracting URL" in line:
        if job.get("status") == "downloading" and job.get("progress") in ("0%", ""):
            job["progress"] = "Đang phân tích link video..."
    elif "Writing video subtitles" in line or "Downloading subtitles" in line:
        job["progress"] = "Đang tải phụ đề VI + EN..."
    elif "[info] Downloading" in line or "[download] Destination:" in line:
        if job.get("progress") in ("0%", "", "Đang phân tích link video..."):
            job["progress"] = "Đang kết nối luồng tải..."


def _sanitize_srt_file(path):
    """Strip UTF-8 BOM & normalize CRLF so Apple mov_text never fails on a-Shell FFmpeg."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        txt = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n").strip()
        if not txt or "-->" not in txt:
            return False
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt + "\n")
        return True
    except OSError:
        return False


def _select_clean_sub_files(sub_files, sub_langs):
    """Sanitize SRT/VTT/ASS files and deduplicate to clean requested languages (max 1 VI + 1 EN when vi,en)."""
    valid = [p for p in sub_files if p and os.path.isfile(p) and os.path.getsize(p) > 10]
    for p in list(valid):
        if p.lower().endswith(".srt") and not _sanitize_srt_file(p):
            valid.remove(p)
    req = [x.strip().lower() for x in (sub_langs or "vi,en").split(",") if x.strip()]
    if not req or "all" in req:
        return valid[:5]
    picked = []
    used = set()
    for lg in req:
        matches = [
            p for p in valid
            if p not in used and any(t in os.path.basename(p).lower() for t in (f".{lg}.", f".{lg}-", f"_{lg}."))
        ]
        if matches:
            # Prefer exact `.vi.srt` / `.en.srt` (human or clean) over `-orig` / `-vi` variants, and larger non-empty files
            matches.sort(key=lambda p: (f".{lg}." not in os.path.basename(p).lower(), -os.path.getsize(p)))
            picked.append(matches[0])
            used.add(matches[0])
    return picked or valid[:2]


def _parallel_download_url(dl_url, req_headers, out_path, total_bytes, on_bytes=None, num_workers=10, chunk_size=2097152):
    """Saturate full Wi-Fi bandwidth using parallel HTTP Range requests with low RAM footprint (<20MB)."""
    base_hdrs = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    if isinstance(req_headers, dict):
        for k, v in req_headers.items():
            if k and v and k.lower() not in ("range", "accept-encoding"):
                base_hdrs[str(k)] = str(v)

    if not total_bytes or total_bytes <= 0:
        rq = urllib.request.Request(dl_url, headers={**base_hdrs, "Range": "bytes=0-0"})
        with urllib.request.urlopen(rq, timeout=20) as rp:
            cr = rp.headers.get("Content-Range") or ""
            m = re.search(r"/(\d+)$", cr)
            if m:
                total_bytes = int(m.group(1))
            elif rp.headers.get("Content-Length"):
                total_bytes = int(rp.headers["Content-Length"])

    if not total_bytes or total_bytes <= 0:
        raise ValueError("Missing Content-Length")

    # Small streams (<4MB) finish in 1 direct Range request (Range header bypasses YouTube 30KB/s throttling!)
    if total_bytes < 4 * 1024 * 1024:
        rq = urllib.request.Request(dl_url, headers={**base_hdrs, "Range": f"bytes=0-{total_bytes - 1}"})
        with urllib.request.urlopen(rq, timeout=30) as rp, open(out_path, "wb") as f:
            while True:
                buf = rp.read(131072)
                if not buf:
                    break
                f.write(buf)
                if on_bytes:
                    on_bytes(len(buf))
        return total_bytes

    with open(out_path, "wb") as f:
        f.truncate(total_bytes)

    ranges = [(s, min(s + chunk_size - 1, total_bytes - 1)) for s in range(0, total_bytes, chunk_size)]
    write_lock = threading.Lock()
    use_pwrite = hasattr(os, "pwrite")
    fd_raw = os.open(out_path, os.O_RDWR | getattr(os, "O_BINARY", 0))

    def _fetch_chunk(bounds):
        start, end = bounds
        expected = end - start + 1
        last_exc = None
        for attempt in range(4):
            written = 0
            try:
                rq = urllib.request.Request(dl_url, headers={**base_hdrs, "Range": f"bytes={start}-{end}"})
                with urllib.request.urlopen(rq, timeout=25) as rp:
                    while True:
                        buf = rp.read(131072)
                        if not buf:
                            break
                        pos = start + written
                        if use_pwrite:
                            os.pwrite(fd_raw, buf, pos)
                        else:
                            with write_lock:
                                os.lseek(fd_raw, pos, os.SEEK_SET)
                                os.write(fd_raw, buf)
                        written += len(buf)
                        if on_bytes:
                            on_bytes(len(buf))
                if written == expected:
                    return expected
                last_exc = IOError(f"Short read {written}/{expected}")
            except Exception as exc:
                last_exc = exc
                if written and on_bytes:
                    on_bytes(-written)
                time.sleep(0.4 * (attempt + 1))
        raise last_exc or IOError("Chunk download failed")

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(num_workers, len(ranges))) as ex:
            futs = [ex.submit(_fetch_chunk, b) for b in ranges]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()
    finally:
        os.close(fd_raw)

    if os.path.getsize(out_path) != total_bytes:
        raise IOError("Size mismatch after parallel download")
    return total_bytes


def _vtt_to_clean_srt(vtt_text):
    """Convert YouTube WebVTT (including auto-captions with <c> tags) to clean non-empty SRT for Apple mov_text."""
    text = (vtt_text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", text)
    cues = []
    ts_re = re.compile(r"(\d{1,2}:)?(\d{2}:\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}:\d{2})[.,](\d{3})")
    for blk in blocks:
        lines = [ln.strip() for ln in blk.split("\n") if ln.strip()]
        if not lines:
            continue
        ts_idx = -1
        for idx, ln in enumerate(lines):
            if "-->" in ln and ts_re.search(ln):
                ts_idx = idx
                break
        if ts_idx < 0:
            continue
        m = ts_re.search(lines[ts_idx])
        if not m:
            continue
        h1 = (m.group(1) or "00:").zfill(3)
        h2 = (m.group(4) or "00:").zfill(3)
        t_start = f"{h1}{m.group(2)},{m.group(3)}"
        t_end = f"{h2}{m.group(5)},{m.group(6)}"
        if t_start == t_end:
            continue
        body_lines = []
        for raw_ln in lines[ts_idx + 1:]:
            cleaned = re.sub(r"<[^>]+>", "", raw_ln)
            cleaned = cleaned.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ").strip()
            if cleaned and (not body_lines or body_lines[-1] != cleaned):
                body_lines.append(cleaned)
        body = "\n".join(body_lines).strip()
        if not body:
            continue
        if cues and cues[-1][2] == body:
            cues[-1] = (cues[-1][0], t_end, body)
        else:
            cues.append((t_start, t_end, body))
    out = []
    for i, (ts, te, body) in enumerate(cues, 1):
        out.append(f"{i}\n{ts} --> {te}\n{body}\n")
    return "\n".join(out)


def _download_subs_from_yt_info(info, sub_langs, temp_dir, prefix, raw_title, auto_subs=True):
    """Download VI + EN subtitles directly from yt-dlp JSON URLs (0 extra yt-dlp calls, avoids 429)."""
    saved = []
    if not isinstance(info, dict):
        return saved
    human_map = info.get("subtitles") or {}
    auto_map = info.get("automatic_captions") or {}
    req_langs = [x.strip().lower() for x in (sub_langs or "vi,en").split(",") if x.strip() and x.strip().lower() != "all"]
    if not req_langs:
        req_langs = ["vi", "en"]

    def _pick_track(track_map, lg):
        # Prefer exact match (`vi`, `en`), then `en-orig`/`en-US`/`vi-orig`, then prefix match
        for key in (lg, f"{lg}-orig", f"{lg}-US", f"{lg}-VN"):
            if key in track_map and track_map[key]:
                return track_map[key]
        for k, v in track_map.items():
            if k.lower().startswith(lg + "-") and v:
                return v
        return None

    for idx, lg in enumerate(req_langs):
        entries = _pick_track(human_map, lg)
        if not entries and auto_subs:
            entries = _pick_track(auto_map, lg)
        if not entries:
            continue
        chosen = None
        for pref_ext in ("vtt", "srt"):
            for ent in entries:
                if (ent.get("ext") or "").lower() == pref_ext and ent.get("url"):
                    chosen = ent
                    break
            if chosen:
                break
        if not chosen:
            continue
        if idx > 0:
            time.sleep(0.5)
        for attempt in range(2):
            try:
                rq = urllib.request.Request(
                    chosen["url"],
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                )
                with urllib.request.urlopen(rq, timeout=15) as rp:
                    raw = rp.read().decode("utf-8-sig", errors="replace")
                srt_body = raw if (chosen.get("ext") or "").lower() == "srt" else _vtt_to_clean_srt(raw)
                if srt_body and "-->" in srt_body:
                    out_sub = os.path.join(temp_dir, f"{prefix}{raw_title}.{lg}.srt")
                    with open(out_sub, "w", encoding="utf-8", newline="\n") as f:
                        f.write(srt_body)
                    saved.append(out_sub)
                break
            except urllib.error.HTTPError as he:
                if he.code == 429 and attempt == 0:
                    time.sleep(1.5)
                    continue
                break
            except Exception:
                break
    return saved


def _try_parallel_yt_download(url, fmt, sort_spec, base_flags, ytdlp_cmd, job, prefix, audio_mode, sub_mode="none", sub_langs="vi,en", auto_subs=True):
    """Extract direct HTTPS YouTube streams (~2.5s) and download at full Wi-Fi speed via parallel Range threads."""
    job["status"] = "downloading"
    job["progress"] = "Đang phân tích link YouTube (đa luồng)..."
    dump_cmd = [*ytdlp_cmd, "--dump-single-json", "--no-playlist", "--no-warnings"]
    if audio_mode == "dual":
        dump_cmd.append("--audio-multistreams")
    dump_cmd.extend(["-f", fmt, "-S", sort_spec])
    # Copy extractor/cookie/deno flags only (skip -o / download flags)
    i = 0
    while i < len(base_flags):
        tok = base_flags[i]
        if tok in ("--cookies", "--extractor-args", "--js-runtimes", "--impersonate", "--referer"):
            dump_cmd.extend([tok, base_flags[i + 1]])
            i += 2
            continue
        i += 1
    dump_cmd.append(url)

    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            dump_cmd, capture_output=True, text=True, timeout=(60 if IS_IOS_ON_DEVICE else 35),
            encoding="utf-8", errors="replace", creationflags=creationflags
        )
        if r.returncode != 0 or not r.stdout.strip():
            return None
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return None

    req_fmts = info.get("requested_formats") or [info]
    streams = []
    for rf in req_fmts:
        proto = (rf.get("protocol") or "").lower()
        s_url = rf.get("url") or ""
        if not s_url or proto not in ("https", "http"):
            return None
        sz = int(rf.get("filesize") or 0)
        streams.append({
            "url": s_url,
            "headers": rf.get("http_headers") or {},
            "size": sz,
            "ext": (rf.get("ext") or "bin").lower(),
            "vcodec": (rf.get("vcodec") or "none").lower(),
            "acodec": (rf.get("acodec") or "none").lower(),
            "lang": (rf.get("language") or "").lower(),
            "note": (rf.get("format_note") or "").lower(),
        })
    if not streams:
        return None

    # Resolve exact Content-Length for any stream missing filesize
    for st in streams:
        if st["size"] <= 0:
            try:
                hdrs = {"User-Agent": "Mozilla/5.0", "Range": "bytes=0-0"}
                for k, v in st["headers"].items():
                    if k.lower() not in ("range", "accept-encoding"):
                        hdrs[k] = v
                rq = urllib.request.Request(st["url"], headers=hdrs)
                with urllib.request.urlopen(rq, timeout=15) as rp:
                    cr = rp.headers.get("Content-Range") or ""
                    m = re.search(r"/(\d+)$", cr)
                    st["size"] = int(m.group(1)) if m else int(rp.headers.get("Content-Length") or 0)
            except Exception:
                return None
        if st["size"] <= 0:
            return None

    # Order audio streams so VI is track 0 and EN is track 1 when dual audio
    v_streams = [s for s in streams if s["vcodec"] != "none"]
    a_streams = [s for s in streams if s["vcodec"] == "none" and s["acodec"] != "none"]
    if len(a_streams) >= 2:
        a_streams.sort(key=lambda s: (not s["lang"].startswith("vi"), not s["lang"].startswith("en")))
    ordered = v_streams + a_streams
    if not ordered:
        return None

    total_all = sum(s["size"] for s in ordered)
    done_all = [0]
    t0 = time.time()
    last_ui = [0.0]
    prog_lock = threading.Lock()

    def _on_bytes(delta):
        with prog_lock:
            done_all[0] = max(0, done_all[0] + delta)
            now = time.time()
            if now - last_ui[0] >= 0.35 or done_all[0] >= total_all:
                last_ui[0] = now
                el = max(0.2, now - t0)
                pct = min(99, int((done_all[0] / max(1, total_all)) * 100))
                mb_s = (done_all[0] / 1048576.0) / el
                rem_s = int((total_all - done_all[0]) / max(1.0, done_all[0] / el)) if done_all[0] > 0 else 0
                job["status"] = "downloading"
                job["progress"] = f"{pct}%"
                job["speed"] = f"{mb_s:.1f}MiB/s"
                job["eta"] = f"{rem_s // 60:02d}:{rem_s % 60:02d}"

    raw_title = _sanitize_ios_filename(str(info.get("title") or "video"))[:70].strip(" .") or "video"
    raw_title = re.sub(r'[\\/:*?"<>|]+', "", raw_title).strip() or "video"
    part_paths = []
    workers = 6 if IS_IOS_ON_DEVICE else 16
    chunk_sz = (1 * 1024 * 1024) if IS_IOS_ON_DEVICE else (4 * 1024 * 1024)
    try:
        for idx, st in enumerate(ordered):
            pp = os.path.join(TEMP_DIR, f"{prefix}s{idx}.{st['ext']}")
            part_paths.append(pp)
            _parallel_download_url(
                st["url"], st["headers"], pp, st["size"],
                on_bytes=_on_bytes, num_workers=workers, chunk_size=chunk_sz
            )

        job["status"] = "converting"
        job["speed"] = ""
        job["eta"] = ""
        job["progress"] = "Đang ghép hình & âm thanh VI+EN..."

        if len(ordered) == 1:
            merged_path = os.path.join(TEMP_DIR, f"{prefix}{raw_title}.{ordered[0]['ext']}")
            os.replace(part_paths[0], merged_path)
            part_paths.clear()
            if sub_mode in ("embed", "hardsub"):
                job["progress"] = "Đang lấy phụ đề VI + EN..."
                _download_subs_from_yt_info(info, sub_langs, TEMP_DIR, prefix, raw_title, auto_subs=auto_subs)
            return merged_path

        v0 = v_streams[0] if v_streams else ordered[0]
        all_mp4_compat = (
            any(v0["vcodec"].startswith(p) for p in ("avc1", "h264", "hev1", "hvc1", "hevc"))
            and all(a["ext"] in ("m4a", "mp4") or a["acodec"].startswith("mp4a") for a in a_streams)
        )
        out_ext = "mp4" if all_mp4_compat else "mkv"
        merged_path = os.path.join(TEMP_DIR, f"{prefix}{raw_title}.{out_ext}")
        ff_cmd = [_get_ffmpeg_exe(), "-y"]
        for pp in part_paths:
            ff_cmd.extend(["-i", pp])
        ff_cmd.extend(["-map", "0:v:0"])
        if v_streams and v_streams[0]["acodec"] != "none" and not a_streams:
            ff_cmd.extend(["-map", "0:a?"])
        for ai in range(len(a_streams)):
            ff_cmd.extend(["-map", f"{ai + 1}:a:0"])
        ff_cmd.extend(["-c", "copy"])
        for ai, ast in enumerate(a_streams):
            lg = ast["lang"]
            ff_cmd.extend([f"-disposition:a:{ai}", "default" if ai == 0 else "0"])
            if lg.startswith("vi"):
                ff_cmd.extend([f"-metadata:s:a:{ai}", "language=vie", f"-metadata:s:a:{ai}", "title=Tiếng Việt", f"-metadata:s:a:{ai}", "handler_name=Tiếng Việt"])
            elif lg.startswith("en"):
                ff_cmd.extend([f"-metadata:s:a:{ai}", "language=eng", f"-metadata:s:a:{ai}", "title=English", f"-metadata:s:a:{ai}", "handler_name=English"])
        ff_cmd.extend(["-max_muxing_queue_size", "1024" if IS_IOS_ON_DEVICE else "4096", merged_path])
        gc.collect()
        mr = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=600, creationflags=creationflags)
        if mr.returncode == 0 and os.path.isfile(merged_path) and os.path.getsize(merged_path) > 10000:
            if sub_mode in ("embed", "hardsub"):
                job["progress"] = "Đang lấy phụ đề VI + EN..."
                _download_subs_from_yt_info(info, sub_langs, TEMP_DIR, prefix, raw_title, auto_subs=auto_subs)
            return merged_path
        if os.path.isfile(merged_path):
            os.remove(merged_path)
        return None
    except Exception:
        return None
    finally:
        for pp in part_paths:
            if os.path.isfile(pp):
                try:
                    os.remove(pp)
                except OSError:
                    pass
        gc.collect()


def _run_ytdlp_stream(cmd, job):
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags
    )
    last_err = ""
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        if "ERROR" in line:
            last_err = line
        _parse_ytdlp_progress(line, job)
    proc.wait()
    return proc.returncode, last_err


def run_phone_download_worker(job_id, url, quality, options=None):
    """Downloads & prepares iPhone 12 media (4K/8K, Dual-Audio, Custom Subs, Lossless Audio)."""
    job = JOBS.get(job_id)
    if not job:
        return

    options = options or {}
    native_video = bool(options.get("native_video", False)) or (IS_IOS_ON_DEVICE and not options.get("original_video", False))
    fast_0s = bool(options.get("fast_0s", False))
    # Never auto-start multi-hour 4K VP9/AV1 CPU transcode on iPhone unless explicitly requested via force/allow_uhd_transcode.
    default_uhd_transcode = (not IS_IOS_ON_DEVICE) and native_video and (not fast_0s)
    allow_uhd_transcode = bool(options.get("allow_uhd_transcode", default_uhd_transcode))
    if IS_IOS_ON_DEVICE and options.get("allow_uhd_transcode") is True and fast_0s:
        allow_uhd_transcode = False
    dual_audio = bool(options.get("dual_audio", False))
    audio_mode = str(options.get("audio_mode") or ("dual" if dual_audio else "original")).lower()
    if audio_mode not in ("original", "vi", "dual"):
        audio_mode = "dual" if dual_audio else "original"
    sub_mode = str(options.get("sub_mode", "none")).lower()
    if quality == "sub":
        sub_mode = "only"
    sub_langs_raw = str(options.get("sub_langs", "vi,en")).strip()
    sub_langs = re.sub(r'[^A-Za-z0-9,._*-]', '', sub_langs_raw) or "vi,en"
    sub_format = str(options.get("sub_format", "srt")).lower()
    if sub_format not in ("srt", "vtt", "ass"):
        sub_format = "srt"
    auto_subs = bool(options.get("auto_subs", True))

    url = _clean_and_resolve_url(url)
    job["status"] = "downloading"
    job["progress"] = "0%"

    prefix = f"vu_{job_id}_"
    out_template = os.path.join(TEMP_DIR, f"{prefix}%(title).70B.%(ext)s")
    u_low = url.lower()

    ytdlp_cmd = _ytdlp_cmd()
    ffmpeg_dir = _find_ffmpeg_dir()
    deno_exe = _find_deno_exe()
    aria2_exe = _find_aria2_exe()

    base_flags = [
        "--newline",
        "--no-mtime",
        "--no-warnings",
        "--windows-filenames",
        "--buffer-size", "256K" if IS_IOS_ON_DEVICE else "1024K",
        "--concurrent-fragments", "4" if IS_IOS_ON_DEVICE else "16",
        "--http-chunk-size", "2M" if IS_IOS_ON_DEVICE else "10M",
        "--socket-timeout", "30",
        "--retries", "10",
        "--fragment-retries", "10",
        "--retry-sleep", "fragment:3",
        "--retry-sleep", "http:3",
        "-o", out_template,
    ]
    if ffmpeg_dir:
        base_flags.extend(["--ffmpeg-location", ffmpeg_dir])

    social_hosts = (
        "tiktok.com", "vm.tiktok", "vt.tiktok",
        "instagram.com", "instagr.am",
        "facebook.com", "fb.watch", "fb.com",
        "douyin.com", "iesdouyin.com", "v.douyin.com",
        "threads.net", "threads.com", "x.com", "twitter.com", "bilibili.com",
    )
    if any(k in u_low for k in social_hosts) and _has_curl_cffi():
        base_flags.extend(["--impersonate", "chrome"])
    if "douyin.com" in u_low or "iesdouyin.com" in u_low:
        base_flags.extend(["--referer", "https://www.douyin.com/"])

    is_yt = ("youtube.com" in u_low or "youtu.be" in u_low)
    cookies_file = _get_valid_cookies_file()
    # On iPhone 12 (residential 4G/Wi-Fi IP), visionos extracts 4K/2K + dual-audio WITHOUT needing YouTube cookies!
    # Skipping cookies on Attempt 1 avoids stale-cookie errors; fallback retries with cookies if needed (age-restricted).
    if cookies_file and not (IS_IOS_ON_DEVICE and is_yt):
        base_flags.extend(["--cookies", cookies_file])

    if is_yt:
        yt_clients = (
            "youtube:player_client=visionos,android_vr"
            if (IS_IOS_ON_DEVICE or not deno_exe)
            else "youtube:player_client=visionos,android_vr,default"
        )
        base_flags.extend(["--extractor-args", yt_clients])
        if deno_exe:
            base_flags.extend(["--js-runtimes", f"deno:{deno_exe}"])

    is_hls = (".m3u8" in u_low or ".mpd" in u_low or "/hls/" in u_low)
    if is_hls:
        base_flags.extend(["--throttled-rate", "100K"])
        ref = _derive_referer(url)
        if ref:
            base_flags.extend(["--referer", ref, "--add-header", f"Origin: {ref.rstrip('/')}"])

    sub_exts = (".srt", ".vtt", ".ass")
    audio_qualities = ("mp3", "audio", "m4a", "flac", "wav")

    try:
        # ---------- MODE A: STANDALONE SUBTITLE (.srt/.vtt/.ass) ----------
        if sub_mode == "only":
            sub_safe_flags = ["--skip-download", "--ignore-no-formats-error", "--ignore-errors", "--retries", "2"]
            job["progress"] = "Đang tìm phụ đề gốc..."
            cmd_s1 = [
                *ytdlp_cmd, *sub_safe_flags, "--write-subs",
                "--sub-langs", sub_langs, "--convert-subs", sub_format
            ] + base_flags + [url]
            _rc, last_err = _run_ytdlp_stream(cmd_s1, job)

            sub_files = [
                f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
                if f.lower().endswith(sub_exts)
            ]
            if not sub_files and auto_subs:
                job["progress"] = "Đang lấy phụ đề tự động gốc..."
                cmd_s2 = [
                    *ytdlp_cmd, *sub_safe_flags, "--write-auto-subs",
                    "--sub-langs", ".*-orig", "--convert-subs", sub_format
                ] + base_flags + [url]
                _rc2, err2 = _run_ytdlp_stream(cmd_s2, job)
                if err2:
                    last_err = err2
                sub_files = [
                    f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
                    if f.lower().endswith(sub_exts)
                ]
                if not sub_files and sub_langs and sub_langs != "all":
                    cmd_s3 = [
                        *ytdlp_cmd, *sub_safe_flags, "--write-auto-subs",
                        "--sub-langs", sub_langs, "--convert-subs", sub_format
                    ] + base_flags + [url]
                    _run_ytdlp_stream(cmd_s3, job)
                    sub_files = [
                        f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
                        if f.lower().endswith(sub_exts)
                    ]

            if sub_files:
                pref_lang = sub_langs.split(",")[0].strip().lower() if sub_langs else "vi"
                sub_files.sort(key=lambda p: (f".{pref_lang}" not in p.lower(), ".vi" not in p.lower(), os.path.getmtime(p)))
                target = sub_files[0]
                clean_name = os.path.basename(target).replace(prefix, "").replace("：", " - ").replace("｜", "-")
                final_path = os.path.join(TEMP_DIR, clean_name)
                if target != final_path:
                    if os.path.exists(final_path):
                        os.remove(final_path)
                    os.rename(target, final_path)
                job["status"] = "done"
                job["progress"] = "100%"
                job["is_subtitle"] = True
                job["filename"] = clean_name
                job["file_size"] = os.path.getsize(final_path)
                job["file_url"] = f"/api/get_temp_file/{urllib.parse.quote(clean_name)}"
                job["view_url"] = f"/api/view_video/{urllib.parse.quote(clean_name)}"
            else:
                job["status"] = "error"
                job["error"] = last_err or "Video này không có phụ đề khả dụng."
            return

        # ---------- MODE B: AUDIO / VIDEO ----------
        cmd = list(ytdlp_cmd)
        if aria2_exe and not is_hls:
            cmd.extend(["--downloader", aria2_exe, "--downloader-args", "aria2c:-x 16 -s 16 -k 1M"])

        if quality in audio_qualities:
            audio_fmt = "m4a" if quality == "audio" else quality
            cmd.extend([
                "-x", "--audio-format", audio_fmt, "--audio-quality", "0",
                "-f", "ba/b", "--embed-thumbnail", "--add-metadata"
            ])
        else:
            height_map = {"2160": 2160, "1440": 1440, "1080": 1080, "720": 720, "480": 480}
            max_h = height_map.get(quality)  # None for "max" / "best" -> uncapped 4K/8K even on Cloud (0s remux)!
            v = "bv*"
            b = "b/best"
            cloud_yt_cap = None
            if CLOUD_MODE:
                _cleanup_old_temp_files(max_age_sec=1800)

            if is_yt and audio_mode == "dual":
                # Focus STRICTLY on Tiếng Việt (Track 0, default) + English (Track 1, switchable in iPhone Files!)
                # Prefer direct HTTPS m4a (ext=m4a) so parallel downloader succeeds cleanly without falling back to m3u8/RAM-heavy yt-dlp!
                fmt = (
                    f"{v}+ba[ext=m4a][format_note!*=?DRC][language^=vi]+ba[ext=m4a][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[format_note!*=?DRC][language^=vi]+ba[format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[ext=m4a][language^=vi]+ba[ext=m4a][language^=en]/"
                    f"{v}+ba[language^=vi]+ba[language^=en]/"
                    f"{v}+ba[ext=m4a][format_note!*=?DRC][language^=vi]/"
                    f"{v}+ba[format_note!*=?DRC][language^=vi]/"
                    f"{v}+ba[ext=m4a][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[format_note!*=?DRC][language^=en]/"
                    f"{v}+ba/{b}"
                )
                cmd.append("--audio-multistreams")
            elif is_yt and audio_mode == "vi":
                fmt = f"{v}+ba[format_note!*=?DRC][language^=vi]/{v}+ba[language^=vi]/{v}+ba/{b}"
            elif is_yt and audio_mode == "original":
                fmt = f"{v}+ba[format_note!*=?DRC][format_note*=original]/{v}+ba[format_note*=original]/{v}+ba[language^=en]/{v}+ba/{b}"
            else:
                fmt = f"{v}+ba/{b}"

            raw_fmt = fmt
            eff_h = max_h or cloud_yt_cap or (2160 if native_video else None)
            res_key = f"res:{eff_h}" if eff_h else "res"
            uhd_target = quality in ("max", "2160", "1440")
            if native_video:
                if is_yt:
                    # Keep the chosen resolution first (4K/60fps > 1080p), then prefer Apple-native codecs when tied.
                    sort_spec = f"{res_key},vcodec:h264,fps,hdr:sdr,aext:m4a,proto,br,size"
                    # On Cloud Free, fast_0s, <=1080p, or iPhone standalone without allow_uhd_transcode:
                    # prefer Apple-native H.264/HEVC first (0s remux) so iPhone/Cloud never stalls CPU-encoding 4K VP9/AV1!
                    if CLOUD_MODE or fast_0s or (not uhd_target) or (IS_IOS_ON_DEVICE and not allow_uhd_transcode):
                        fmt = f"{_native_source_selector(raw_fmt)}/{raw_fmt}"
                else:
                    # IG / TikTok / FB / Douyin short videos:
                    # Respect extractor preference first (no watermark, skip bytevc2), then ALWAYS pick MAX resolution,
                    # preferring Apple-native H.264/HEVC (0s copy/retag) when tied at the same max resolution!
                    sort_spec = f"ie_pref,{res_key},vcodec:h264,fps,hdr:sdr,aext:m4a,proto,br,size"
            elif is_yt:
                # proto before br -> fast direct HTTPS streams (313 4K / 137 1080p) instead of slow m3u8_native fragments (625/270)
                sort_spec = f"{res_key},fps,hdr:12,vcodec:h264,aext:m4a,proto,br,size"
            else:
                # Best resolution first, avoiding watermarked/unplayable streams, then H.264/HEVC > VP9/AV1
                sort_spec = f"ie_pref,{res_key},vcodec:h264,fps,hdr:sdr,aext:m4a,proto,br,size"
            cmd.extend([
                "-f", fmt,
                "-S", sort_spec,
                "--merge-output-format", "mp4/mkv",
            ])

            if is_yt and sub_mode in ("embed", "hardsub"):
                # Human-uploaded subs never trigger 429; auto-subs are fetched safely in Step 2 below
                cmd.extend(["--write-subs", "--sub-langs", sub_langs, "--convert-subs", sub_format])

        cmd.extend(base_flags)
        cmd.append(url)

        used_parallel = False
        finished_media = []
        last_err = ""
        if is_yt and not is_hls and not aria2_exe and quality not in audio_qualities:
            p_path = _try_parallel_yt_download(
                url, fmt, sort_spec, base_flags, ytdlp_cmd, job, prefix, audio_mode,
                sub_mode=sub_mode, sub_langs=sub_langs, auto_subs=auto_subs
            )
            if p_path and os.path.isfile(p_path):
                finished_media = [p_path]
                used_parallel = True

        if not finished_media:
            _rc, last_err = _run_ytdlp_stream(cmd, job)
            all_matches = glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            finished_media = [
                f for f in all_matches
                if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
                and not f.lower().endswith(sub_exts)
            ]

        if not finished_media and not is_yt and aria2_exe and not is_hls:
            no_aria_cmd = []
            skip_next = False
            for tok in cmd[:-1]:
                if skip_next:
                    skip_next = False
                    continue
                if tok in ("--downloader", "--downloader-args"):
                    skip_next = True
                    continue
                no_aria_cmd.append(tok)
            no_aria_cmd.append(url)
            _rc_fb, err_fb = _run_ytdlp_stream(no_aria_cmd, job)
            if err_fb:
                last_err = err_fb
            all_matches = glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            finished_media = [
                f for f in all_matches
                if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
                and not f.lower().endswith(sub_exts)
            ]

        if not finished_media and is_yt:
            fallback_cmd = []
            skip_next = False
            for tok in cmd[:-1]:
                if skip_next:
                    skip_next = False
                    continue
                if tok == "--cookies":
                    skip_next = True
                    continue
                if tok.startswith("youtube:player_client="):
                    fallback_cmd.append("youtube:player_client=visionos,android_vr,mweb,ios")
                else:
                    fallback_cmd.append(tok)
            if _has_curl_cffi():
                fallback_cmd.extend(["--impersonate", "chrome"])
            if IS_IOS_ON_DEVICE and cookies_file and "--cookies" not in fallback_cmd:
                fallback_cmd.extend(["--cookies", cookies_file])
            fallback_cmd.append(url)
            _rc2, err2 = _run_ytdlp_stream(fallback_cmd, job)
            if err2:
                last_err = err2
            all_matches = glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            finished_media = [
                f for f in all_matches
                if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
                and not f.lower().endswith(sub_exts)
            ]

        if not finished_media and is_yt and CLOUD_MODE:
            fallback_cmd3 = []
            for tok in cmd[:-1]:
                if tok.startswith("youtube:player_client="):
                    fallback_cmd3.append("youtube:player_client=tv,web_embedded,web_safari,mweb")
                else:
                    fallback_cmd3.append(tok)
            fallback_cmd3.append(url)
            _rc3, err3 = _run_ytdlp_stream(fallback_cmd3, job)
            if err3:
                last_err = err3
            all_matches = glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            finished_media = [
                f for f in all_matches
                if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
                and not f.lower().endswith(sub_exts)
            ]

        sub_files = [
            f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            if f.lower().endswith(sub_exts)
        ]

        # Step 1b: Only call yt-dlp for human subs if parallel downloader did not already fetch them
        if finished_media and used_parallel and sub_mode in ("embed", "hardsub") and not sub_files:
            try:
                job["progress"] = "Đang tải phụ đề gốc VI + EN..."
                cmd_hsub = [
                    *ytdlp_cmd, "--skip-download", "--ignore-no-formats-error", "--ignore-errors", "--retries", "2",
                    "--write-subs", "--sub-langs", sub_langs, "--convert-subs", sub_format,
                ] + base_flags + [url]
                _run_ytdlp_stream(cmd_hsub, job)
                sub_files = [
                    f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
                    if f.lower().endswith(sub_exts)
                ]
            except Exception:
                pass

        # Step 2 (Safe auto-sub backfill): fetch any requested sub language (vi / en) missing from Step 1 (YouTube only)
        if finished_media and is_yt and sub_mode in ("embed", "hardsub") and auto_subs:
            req_langs = [x.strip().lower() for x in sub_langs.split(",") if x.strip() and x.strip().lower() != "all"]
            missing_langs = [
                lg for lg in req_langs
                if not any(any(t in os.path.basename(sf).lower() for t in (f".{lg}.", f".{lg}-", f"_{lg}.")) for sf in sub_files)
            ]
            if not sub_files or missing_langs:
                try:
                    auto_lang_arg = ",".join(missing_langs) if missing_langs else ".*-orig"
                    job["progress"] = f"Đang lấy phụ đề tự động ({auto_lang_arg})..."
                    cmd_auto = [
                        *ytdlp_cmd, "--skip-download", "--ignore-no-formats-error", "--ignore-errors", "--retries", "2",
                        "--write-auto-subs", "--sub-langs", auto_lang_arg,
                        "--convert-subs", sub_format
                    ] + base_flags + [url]
                    _run_ytdlp_stream(cmd_auto, job)
                    sub_files = [
                        f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
                        if f.lower().endswith(sub_exts)
                    ]
                    # Second backfill with web/default client if auto-translated VI or EN still missing on YouTube
                    still_missing = [
                        lg for lg in req_langs
                        if not any(any(t in os.path.basename(sf).lower() for t in (f".{lg}.", f".{lg}-", f"_{lg}.")) for sf in sub_files)
                    ]
                    if is_yt and still_missing:
                        web_flags = [
                            ("youtube:player_client=web,default" if tok.startswith("youtube:player_client=") else tok)
                            for tok in base_flags
                        ]
                        cmd_auto2 = [
                            *ytdlp_cmd, "--skip-download", "--ignore-no-formats-error", "--ignore-errors", "--retries", "2",
                            "--write-auto-subs", "--sub-langs", ",".join(still_missing),
                            "--convert-subs", sub_format
                        ] + web_flags + [url]
                        _run_ytdlp_stream(cmd_auto2, job)
                        sub_files = [
                            f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
                            if f.lower().endswith(sub_exts)
                        ]
                except Exception:
                    pass

        if finished_media:
            target = finished_media[0]
            pref_lang = sub_langs.split(",")[0].strip().lower() if sub_langs else "vi"
            sub_key_fn = lambda p: (
                not any(t in os.path.basename(p).lower() for t in (f".{pref_lang}.", f".{pref_lang}-", f"_{pref_lang}.")),
                not any(t in os.path.basename(p).lower() for t in (".vi.", ".vi-", "_vi.")),
                not any(t in os.path.basename(p).lower() for t in (".en.", ".en-", "_en.")),
                os.path.getmtime(p),
            )
            all_raw_subs = list(sub_files)
            sub_files = _select_clean_sub_files(sub_files, sub_langs)
            best_sub = None
            if sub_files:
                sub_files.sort(key=sub_key_fn)
                best_sub = sub_files[0]

            if quality not in audio_qualities:
                gc.collect()
                if sub_mode == "hardsub" and best_sub:
                    target = _burn_hardsub_into_mp4(target, best_sub, job_id, job=job)
                else:
                    target = _ensure_iphone_camera_roll_mp4(
                        target,
                        sub_path=sub_files,
                        embed_sub=(sub_mode == "embed"),
                        job=job,
                        audio_mode=audio_mode,
                        native_video=native_video,
                        allow_uhd_transcode=allow_uhd_transcode,
                    )

            actual_path = _publish_phone_file(target, prefix, job_id)
            v_c, a_c, w_px, h_px, _dur = _probe_media_info(actual_path)
            if native_video and quality not in audio_qualities:
                job["photos_compatible"] = (
                    actual_path.lower().endswith(".mp4")
                    and _iphone_playable_video(v_c, w_px, h_px)
                    and a_c in ("", "aac")
                )
                if not job["photos_compatible"] and sub_mode != "hardsub" and not is_hls:
                    # The maximum-quality original is already saved. Try a compatible source rendition.
                    alt_prefix = f"vu_{job_id}_photos_"
                    alt_template = os.path.join(TEMP_DIR, f"{alt_prefix}%(title).61B - iPhone.%(ext)s")
                    alt_flags = list(base_flags)
                    alt_flags[alt_flags.index("-o") + 1] = alt_template
                    job.update(status="downloading", progress="Đang tải thêm bản tương thích Kho Ảnh")
                    alt_cmd = [
                        *ytdlp_cmd, *(["--audio-multistreams"] if is_yt and audio_mode == "dual" else []),
                        "-f", _native_source_selector(raw_fmt), "-S", sort_spec,
                        "--merge-output-format", "mp4/mkv", *alt_flags, url,
                    ]
                    alt_rc, _ = _run_ytdlp_stream(alt_cmd, job)
                    if alt_rc == 0:
                        alternatives = glob.glob(os.path.join(TEMP_DIR, f"{alt_prefix}*.mp4"))
                        alternatives += glob.glob(os.path.join(TEMP_DIR, f"{alt_prefix}*.mkv"))
                        for alt in alternatives:
                            alt = _ensure_iphone_camera_roll_mp4(
                                alt, sub_path=sub_files, embed_sub=sub_mode == "embed",
                                job=job, audio_mode=audio_mode, native_video=True,
                            )
                            av, aa, aw, ah, ad = _probe_media_info(alt)
                            if alt.lower().endswith(".mp4") and _iphone_playable_video(av, aw, ah) and aa in ("", "aac") and ad > 0:
                                unplayable_prev = actual_path
                                actual_path = _publish_phone_file(alt, alt_prefix, job_id)
                                if unplayable_prev and unplayable_prev != actual_path and os.path.isfile(unplayable_prev):
                                    try:
                                        os.remove(unplayable_prev)
                                    except OSError:
                                        pass
                                job["photos_compatible"] = True
                                v_c, a_c, w_px, h_px = av, aa, aw, ah
                                break
            fname = os.path.basename(actual_path)
            if v_c == "hevc_retag":
                v_c = "hevc"

            published_subs = []
            if sub_files and sub_mode in ("embed", "hardsub"):
                sub_files.sort(key=sub_key_fn)
                for si, sub_src in enumerate(sub_files):
                    sub_clean = _sanitize_ios_filename(os.path.basename(sub_src).replace(prefix, ""))
                    sub_final = os.path.join(TEMP_DIR, sub_clean)
                    try:
                        if sub_src != sub_final:
                            if IS_IOS_ON_DEVICE and os.path.exists(sub_final):
                                sub_stem, sub_ext = os.path.splitext(sub_clean)
                                sub_clean = f"{sub_stem} ({job_id}){sub_ext}"
                                sub_final = os.path.join(TEMP_DIR, sub_clean)
                            os.replace(sub_src, sub_final)
                        published_subs.append(sub_clean)
                        if si == 0:
                            job["sub_filename"] = sub_clean
                            job["sub_file_url"] = f"/api/get_temp_file/{urllib.parse.quote(sub_clean)}"
                    except Exception:
                        pass
            # Clean any unused raw temp subtitle variants
            for extra_sub in all_raw_subs:
                if extra_sub not in sub_files and os.path.isfile(extra_sub):
                    try:
                        os.remove(extra_sub)
                    except OSError:
                        pass

            final_auds = _probe_audio_streams(actual_path)
            job["audio_tracks"] = [
                (s.get("title") or ("Tiếng Việt" if (s.get("lang") or "").startswith("vi") else ("English" if (s.get("lang") or "").startswith("en") else (s.get("lang") or "Default"))))
                for s in final_auds
            ]
            job["sub_filenames"] = published_subs
            job["status"] = "done"
            job["progress"] = "100%"
            job["filename"] = fname
            job["file_size"] = os.path.getsize(actual_path) if os.path.isfile(actual_path) else 0
            job["duration_sec"] = round(_dur or 0, 1)
            job["video_width"] = w_px
            job["video_height"] = h_px
            job["video_resolution"] = f"{w_px}×{h_px}" if (w_px and h_px) else (f"{h_px}p" if h_px else "")
            job["video_codec"] = v_c
            job["audio_codec"] = a_c
            job["file_url"] = f"/api/get_temp_file/{urllib.parse.quote(fname)}"
            job["view_url"] = f"/api/view_video/{urllib.parse.quote(fname)}"
        else:
            err_msg = last_err or "Không tải được video từ liên kết này"
            if CLOUD_MODE and is_yt and (
                "player response" in err_msg.lower()
                or "not a bot" in err_msg.lower()
                or "reloaded" in err_msg.lower()
            ):
                err_msg = f"YouTube đang chặn IP Cloud Render ({err_msg[:200]}) — hãy nạp lại YouTube Cookies hoặc dùng a-Shell / PC Turbo!"
            job["status"] = "error"
            job["error"] = err_msg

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
        dirs = [TEMP_DIR, PERSISTENT_TEMP] if temp_only else [TEMP_DIR, PERSISTENT_TEMP, DESKTOP_DIR, "D:\\"]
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
                    self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                try:
                    with open(target, "rb") as f:
                        f.seek(start)
                        remaining = length
                        while remaining > 0:
                            buf = f.read(min(524288, remaining))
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
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        try:
            with open(target, "rb") as f:
                while chunk := f.read(524288):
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
            has_ck = bool(_get_valid_cookies_file())
            ytdlp_ver = getattr(PWAHandler, "_ytdlp_ver_cache", "")
            if not ytdlp_ver:
                if IS_IOS_ON_DEVICE and os.path.isfile(os.path.join(PWA_DIR, "yt-dlp")):
                    try:
                        import zipfile
                        with zipfile.ZipFile(os.path.join(PWA_DIR, "yt-dlp")) as _zf:
                            _vt = _zf.read("yt_dlp/version.py").decode("utf-8", errors="ignore")
                            _vm = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", _vt)
                            if _vm:
                                ytdlp_ver = _vm.group(1).strip()
                    except Exception:
                        pass
                if not ytdlp_ver:
                    try:
                        import yt_dlp.version as _ydv
                        ytdlp_ver = str(getattr(_ydv, "__version__", "") or "").strip()
                    except Exception:
                        pass
                if not ytdlp_ver:
                    try:
                        _vr = subprocess.run(
                            [*_ytdlp_cmd(), "--version"],
                            capture_output=True, text=True, timeout=8,
                            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
                        )
                        if _vr.returncode == 0:
                            ytdlp_ver = (_vr.stdout or "").strip()
                    except Exception:
                        pass
                if ytdlp_ver:
                    PWAHandler._ytdlp_ver_cache = ytdlp_ver
            payload = {
                "status": "ok" if (port or CLOUD_MODE) else "pc_only",
                "app": "VU DOWNLOADER FINAL",
                "version": "4.0.0",
                "edition": (
                    "iPhone 12 a-Shell (Mạng trực tiếp)"
                    if IS_IOS_ON_DEVICE
                    else ("Cloud 24/7 Standalone" if CLOUD_MODE else "PC Turbo + iPhone 12 Liquid Glass")
                ),
                "cloud_mode": CLOUD_MODE and (not IS_IOS_ON_DEVICE),
                "ios_on_device": IS_IOS_ON_DEVICE,
                "bridge_connected": bool(port),
                "bridge_port": port,
                "aria2_enabled": bool(_find_aria2_exe()),
                "cookies_set": has_ck,
                "ytdlp_version": ytdlp_ver,
                "local_ip": get_local_ip(),
                "mdns_host": get_mdns_host()
            }
            body = json.dumps(payload).encode("utf-8")
            self._cors(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)
            return

        if path == "/api/cookies_status":
            cookies_file = COOKIES_FILE
            has_ck = os.path.isfile(cookies_file) and os.path.getsize(cookies_file) > 20
            body = json.dumps({"cookies_set": has_ck}).encode("utf-8")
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

        if self.path == "/api/set_cookies":
            ck = (data.get("cookies") or "").strip()
            cookies_file = COOKIES_FILE
            if not ck:
                resp = json.dumps({"status": "error", "message": "Nội dung cookies trống"}).encode("utf-8")
                self._cors(400)
            else:
                norm_ck = _normalize_cookies_to_netscape(ck)
                with open(cookies_file, "w", encoding="utf-8") as f:
                    f.write(norm_ck)
                resp = json.dumps({"status": "success", "cookies_set": True, "converted": ck.startswith(("{", "["))}).encode("utf-8")
                self._cors(200)
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self._safe_write(resp)
            return

        if self.path == "/api/clear_cookies":
            cookies_file = COOKIES_FILE
            if os.path.isfile(cookies_file):
                try:
                    os.remove(cookies_file)
                except Exception:
                    pass
            resp = json.dumps({"status": "success", "cookies_set": False}).encode("utf-8")
            self._cors(200)
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self._safe_write(resp)
            return

        if self.path == "/api/prepare_phone_download":
            _cleanup_old_temp_files()
            url = _clean_and_resolve_url(data.get("url", "").strip())
            quality = str(data.get("quality", "max")).lower()
            options = {
                "native_video": bool(data.get("native_video", False)),
                "fast_0s": bool(data.get("fast_0s", False)),
                "original_video": bool(data.get("original_video", False)),
                "allow_uhd_transcode": bool(data.get("allow_uhd_transcode", not IS_IOS_ON_DEVICE)),
                "dual_audio": bool(data.get("dual_audio", False)),
                "audio_mode": str(data.get("audio_mode") or ("dual" if data.get("dual_audio") else "original")).lower(),
                "sub_mode": str(data.get("sub_mode", "none")).lower(),
                "sub_langs": str(data.get("sub_langs", "vi,en")),
                "sub_format": str(data.get("sub_format", "srt")).lower(),
                "auto_subs": bool(data.get("auto_subs", True)),
            }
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
                "options": options,
                "status": "queued",
                "progress": "0%",
                "created_at": time.time()
            }
            t = threading.Thread(target=run_phone_download_worker, args=(job_id, url, quality, options), daemon=True)
            t.start()

            resp = json.dumps({"status": "success", "job_id": job_id}).encode("utf-8")
            self._cors(200)
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self._safe_write(resp)
            return

        if self.path == "/api/info":
            url = _clean_and_resolve_url(data.get("url", "").strip())
            if not url:
                resp = json.dumps({"status": "error", "message": "Thiếu URL"}).encode("utf-8")
                self._cors(400)
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self._safe_write(resp)
                return

            try:
                ytdlp_cmd = _ytdlp_cmd()
                deno_exe = _find_deno_exe()
                u_low = url.lower()
                cmd = [*ytdlp_cmd, "--dump-json", "-s", "--no-warnings"]
                social_hosts = (
                    "tiktok.com", "vm.tiktok", "vt.tiktok",
                    "instagram.com", "instagr.am",
                    "facebook.com", "fb.watch", "fb.com",
                    "douyin.com", "iesdouyin.com", "v.douyin.com",
                    "threads.net", "threads.com", "x.com", "twitter.com",
                )
                if any(k in u_low for k in social_hosts) and _has_curl_cffi():
                    cmd.extend(["--impersonate", "chrome"])
                if "douyin.com" in u_low or "iesdouyin.com" in u_low:
                    cmd.extend(["--referer", "https://www.douyin.com/"])
                cookies_file = _get_valid_cookies_file()
                if cookies_file:
                    cmd.extend(["--cookies", cookies_file])
                if "youtube.com" in u_low or "youtu.be" in u_low:
                    yt_clients = (
                        "youtube:player_client=visionos,android_vr,ios,default"
                        if (IS_IOS_ON_DEVICE or not deno_exe)
                        else "youtube:player_client=default,visionos,android_vr"
                    )
                    cmd.extend(["--extractor-args", yt_clients])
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
                    heights = sorted({
                        int(f.get("height") or 0)
                        for f in (info.get("formats") or [])
                        if f.get("height") and f.get("vcodec") != "none"
                    }, reverse=True)
                    sub_langs = sorted(list({
                        *list((info.get("subtitles") or {}).keys()),
                    }))[:16]
                    auto_langs = sorted(list({
                        k for k in (info.get("automatic_captions") or {}).keys()
                        if k in ("vi", "en", "zh-Hans", "zh-Hant", "ja", "ko", "fr", "es") or k.endswith("-orig")
                    }))[:10]
                    audio_langs = sorted({
                        str(f.get("language") or "")
                        for f in (info.get("formats") or [])
                        if f.get("acodec") and f.get("acodec") != "none" and f.get("language")
                    })
                    resp = json.dumps({
                        "status": "success",
                        "title": info.get("title", ""),
                        "thumbnail": info.get("thumbnail", ""),
                        "duration": info.get("duration_string", ""),
                        "uploader": info.get("uploader", ""),
                        "view_count": info.get("view_count", 0),
                        "max_height": heights[0] if heights else 0,
                        "available_heights": heights[:8],
                        "sub_langs": sub_langs,
                        "auto_sub_langs": auto_langs,
                        "audio_langs": audio_langs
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
    if IS_IOS_ON_DEVICE:
        return http.server.ThreadingHTTPServer(("127.0.0.1", port), PWAHandler)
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
