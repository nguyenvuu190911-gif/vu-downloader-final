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
import struct
import http.client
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


def _verify_mp4_boxes(filepath):
    """Pure-Python ISO BMFF box validator (<1ms, 0 subprocesses, 0 RAM leak on iOS, supports >4GB 64-bit boxes)."""
    try:
        file_size = os.path.getsize(filepath)
        if file_size < 32:
            return False
        has_ftyp = False
        has_moov = False
        has_moof = False
        pos = 0
        with open(filepath, "rb") as f:
            for _ in range(128):
                if pos + 8 > file_size:
                    break
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                box_size, box_type = struct.unpack(">I4s", hdr)
                if box_size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    box_size = struct.unpack(">Q", ext)[0]
                    if box_size < 16:
                        break
                elif box_size == 0:
                    box_size = file_size - pos
                elif box_size < 8:
                    break
                if pos + box_size > file_size:
                    return False
                if box_type == b"ftyp":
                    has_ftyp = True
                elif box_type == b"moov":
                    has_moov = (box_size > 16)
                elif box_type == b"moof":
                    has_moof = True
                pos += box_size
        return has_ftyp and has_moov and (not has_moof)
    except OSError:
        return False


def _load_ytdlp_module():
    """Import yt_dlp directly in-process (from zipapp on iOS a-Shell) to avoid nested Python subprocess RAM leaks."""
    if IS_IOS_ON_DEVICE:
        ios_nightly = os.path.join(PWA_DIR, "yt-dlp")
        if os.path.isfile(ios_nightly) and ios_nightly not in sys.path:
            sys.path.insert(0, ios_nightly)
    try:
        import yt_dlp
        return yt_dlp
    except Exception:
        return None


def _release_ios_memory_before_ffmpeg():
    """Flush Python regex, linecache, and URL opener caches before heavy iOS FFmpeg runs."""
    if not IS_IOS_ON_DEVICE:
        return
    try:
        import linecache
        linecache.clearcache()
    except Exception:
        pass
    try:
        re.purge()
    except Exception:
        pass
    try:
        urllib.request.urlcleanup()
    except Exception:
        pass
    gc.collect()


def _run_ffmpeg_with_progress(cmd, cwd, duration_sec, job, label):
    _release_ios_memory_before_ffmpeg()
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    full_cmd = [cmd[0], "-loglevel", "error", "-progress", "pipe:1", "-nostats"] + cmd[1:]
    proc = subprocess.Popen(
        full_cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=creationflags
    )
    out_candidate = ""
    if cmd and cmd[-1] and not cmd[-1].startswith("-"):
        out_candidate = cmd[-1] if os.path.isabs(cmd[-1]) else os.path.join(cwd, cmd[-1])
    last_activity = [time.time()]
    last_out_size = [-1]
    last_out_mtime = [0.0]
    last_us = [-1]
    stalled = [False]
    stop_evt = threading.Event()
    stall_limit = 240.0 if IS_IOS_ON_DEVICE else 600.0
    max_wall = 21600.0 if IS_IOS_ON_DEVICE else 7200.0
    started_at = time.time()

    def _watch_progress():
        while not stop_evt.wait(2.5):
            if proc.poll() is not None:
                return
            now = time.time()
            if out_candidate and os.path.isfile(out_candidate):
                try:
                    st_out = os.stat(out_candidate)
                    if st_out.st_size > last_out_size[0] or st_out.st_mtime > last_out_mtime[0]:
                        last_out_size[0] = st_out.st_size
                        last_out_mtime[0] = st_out.st_mtime
                        last_activity[0] = now
                except OSError:
                    pass
            if (now - last_activity[0] > stall_limit) or (now - started_at > max_wall):
                stalled[0] = True
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except Exception:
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
            if (line.startswith("out_time_us=") or line.startswith("out_time_ms=")) and job:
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


def _ios_native_video_flags(ffmpeg_exe, width, height, fps=0.0, probe_encoders=True):
    """Build prioritized Apple iOS FFmpeg encoder flag sets (clean VideoToolbox -> software fallback, no fragile realtime flags)."""
    available = {"hevc_videotoolbox", "h264_videotoolbox", "libx264"}
    if probe_encoders:
        try:
            info = subprocess.run(
                [ffmpeg_exe, "-hide_banner", "-encoders"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=12,
            )
            parsed = set(re.findall(r"(?m)^\s*V[.A-Z]{5}\s+(\S+)", info.stdout + "\n" + info.stderr))
            if parsed:
                available = parsed
        except (OSError, subprocess.SubprocessError):
            return []
    pixels = max(1, (width or 1920) * (height or 1080))
    if pixels >= 5_800_000 and (fps or 0) >= 45:
        bitrate, maxr = "18M", "26M"
    elif pixels >= 5_800_000:
        bitrate, maxr = "12M", "18M"
    elif pixels >= 2_600_000:
        bitrate, maxr = "9M", "14M"
    else:
        bitrate, maxr = "5500k", "8M"
    flags = []
    if "hevc_videotoolbox" in available:
        # Attempt 1: Hardware-only max-speed Apple Silicon VideoToolbox (falls back in <0.5s if unsupported on older builds)
        flags.append(["-c:v", "hevc_videotoolbox", "-profile:v", "main", "-prio_speed", "1", "-allow_sw", "0", "-b:v", bitrate, "-pix_fmt", "yuv420p", "-tag:v", "hvc1"])
        # Attempt 2: Proven iPhone 8 iOS 16 VideoToolbox Main profile (8-bit Apple Photos native)
        flags.append(["-c:v", "hevc_videotoolbox", "-profile:v", "main", "-b:v", bitrate, "-pix_fmt", "yuv420p", "-tag:v", "hvc1"])
        flags.append(["-c:v", "hevc_videotoolbox", "-b:v", bitrate, "-tag:v", "hvc1"])
    if "h264_videotoolbox" in available:
        flags.append(["-c:v", "h264_videotoolbox", "-b:v", bitrate, "-pix_fmt", "yuv420p", "-tag:v", "avc1"])
        flags.append(["-c:v", "h264_videotoolbox", "-b:v", bitrate, "-tag:v", "avc1"])
    # Never run CPU libx264 software encode on >1080p (2K/4K) on 2GB RAM iPhone (guarantees Jetsam OOM / multi-hour hang)
    if "libx264" in available and pixels <= (1920 * 1080 * 1.15):
        flags.append(["-threads", "2", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "fastdecode", "-crf", "22", "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", "-tag:v", "avc1"])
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
    # Crucial iOS fix: if >=2 audio tracks BOTH have default=1, iOS plays both voices simultaneously;
    # if 1 audio track has default=0 (disabled), Apple Safari/Photos can play it muted!
    multi_audio_conflict = len(audio_streams) >= 2 and sum(1 for s in audio_streams if s["default"]) != 1
    single_audio_disabled = len(audio_streams) == 1 and not audio_streams[0]["default"]
    clean_mp4 = is_mp4 and (IS_IOS_ON_DEVICE or _mp4_has_clean_faststart(filepath))

    if clean_mp4 and v_ok and a_ok and not has_sub and not multi_audio_conflict and not single_audio_disabled:
        return filepath
    work_dir = os.path.dirname(filepath)
    base_no_ext = os.path.splitext(filepath)[0]
    tmp_out = base_no_ext + "_ioscompat.mp4"
    final_mp4 = base_no_ext + ".mp4"
    src_size = os.path.getsize(filepath) if os.path.isfile(filepath) else 0
    # Put moov atom at front (+faststart) only for <=64MB on iOS (skips 15-30s second-pass flash rewrite; local Files/Gallery play moov-at-end instantly!)
    fs_limit = 67108864 if IS_IOS_ON_DEVICE else 4294967296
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
            # Use 3 VP9/AV1 decoder threads (2 Monsoon + 1 Mistral cores on A11) for +30% faster decode while staying well under 2GB Jetsam
            hw_in = ["-threads", "3", "-filter_threads", "1", "-filter_complex_threads", "1"]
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
            if IS_IOS_ON_DEVICE:
                c.extend(["-threads", "2"])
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
                c.extend(["-c:a", "aac", "-b:a", "256k", "-ac", "2"])
            # Force mutually-exclusive alternate_group=1 on iOS: ONLY track 0 default/enabled, track 1+ disabled!
            if len(audio_streams) == 1:
                c.extend(["-disposition:a:0", "default"])
            elif len(audio_streams) >= 2:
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
                slg = _sub_lang_from_filename(sp)
                if slg == "vi":
                    c.extend([f"-metadata:s:s:{si}", "language=vie", f"-metadata:s:s:{si}", "title=Tiếng Việt", f"-metadata:s:s:{si}", "handler_name=Tiếng Việt"])
                elif slg == "en":
                    c.extend([f"-metadata:s:s:{si}", "language=eng", f"-metadata:s:s:{si}", "title=English", f"-metadata:s:s:{si}", "handler_name=English"])
                elif slg == "zh":
                    c.extend([f"-metadata:s:s:{si}", "language=chi", f"-metadata:s:s:{si}", "title=中文"])
                elif slg == "ja":
                    c.extend([f"-metadata:s:s:{si}", "language=jpn", f"-metadata:s:s:{si}", "title=日本語"])
                elif slg == "ko":
                    c.extend([f"-metadata:s:s:{si}", "language=kor", f"-metadata:s:s:{si}", "title=한국어"])

        mux_q = "512" if IS_IOS_ON_DEVICE else "4096"
        c.extend([*extra_flags, *mov_flags, "-max_muxing_queue_size", mux_q, os.path.basename(tmp_out)])
        return c

    try:
        label = "Đang đóng gói MP4 siêu tốc" if v_copy else ("Đang chuẩn hóa MP4 cho iPhone" if CLOUD_MODE else "Đang chuyển mã GPU siêu tốc")
        if native_video and not v_copy and IS_IOS_ON_DEVICE:
            # Skip benchmark probe loop on iOS to prevent cumulative in-process a-Shell FFmpeg memory leaks
            flags = _ios_native_video_flags(ffmpeg_exe, w_px, h_px, probe_encoders=False)
            commands = [_build_ff_cmd(encoder_flags=opt) for opt in flags]
            if has_sub:
                commands.extend([_build_ff_cmd(encoder_flags=opt, include_subs=False) for opt in flags])
            label = "Đang chuyển mã 4K -> Gallery (VideoToolbox)" if is_uhd else "Đang chuyển sang định dạng Kho Ảnh"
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


def _sub_lang_from_filename(filepath):
    """Extract normalized language code from trailing `.vi.srt` / `.en-US.srt` / `_vi.srt` suffix (immune to title collisions)."""
    stem = os.path.splitext(os.path.basename(filepath))[0].lower()
    m = re.search(r"[._]([a-z]{2,3})(?:-[a-z0-9]+)?$", stem)
    return m.group(1) if m else ""


def _sanitize_srt_file(path):
    """Strip UTF-8 BOM, zero-width spaces & normalize CRLF so Apple mov_text never fails on a-Shell FFmpeg."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        txt = raw.decode("utf-8-sig", errors="replace").replace("\u200b", "").replace("\r\n", "\n").replace("\r", "\n").strip()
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


def _resolve_redirect_and_size(dl_url, base_hdrs, total_bytes):
    """Resolve HTTP redirects (up to 5 hops) and probe exact Content-Length via Range: bytes=0-0."""
    cur_url = dl_url
    ssl_ctx = ssl.create_default_context()
    for _ in range(6):
        parsed = urllib.parse.urlparse(cur_url)
        is_https = parsed.scheme.lower() == "https"
        host = parsed.hostname
        port = parsed.port or (443 if is_https else 80)
        path_q = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
        conn = (
            http.client.HTTPSConnection(host, port, timeout=20, context=ssl_ctx)
            if is_https
            else http.client.HTTPConnection(host, port, timeout=20)
        )
        try:
            hdrs = {**base_hdrs, "Range": "bytes=0-0", "Connection": "close"}
            conn.request("GET", path_q, headers=hdrs)
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc:
                    break
                cur_url = urllib.parse.urljoin(cur_url, loc)
                continue
            if resp.status not in (200, 206):
                break
            cr = resp.getheader("Content-Range") or ""
            cl = resp.getheader("Content-Length") or ""
            if not total_bytes or total_bytes <= 0:
                m = re.search(r"/(\d+)$", cr)
                if m:
                    total_bytes = int(m.group(1))
                elif resp.status == 200 and cl.isdigit():
                    total_bytes = int(cl)
            break
        finally:
            try:
                conn.close()
            except Exception:
                pass
    return cur_url, total_bytes


def _parallel_download_url(dl_url, req_headers, out_path, total_bytes, on_bytes=None, num_workers=10, chunk_size=8388608):
    """Saturate full Wi-Fi bandwidth using persistent HTTP/1.1 Keep-Alive Range sockets with adaptive tail chunking (<14MB RAM)."""
    base_hdrs = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    if isinstance(req_headers, dict):
        for k, v in req_headers.items():
            if k and v and k.lower() not in ("range", "accept-encoding", "connection", "host"):
                base_hdrs[str(k)] = str(v)

    # Avoid unnecessary Range: bytes=0-0 probe when filesize is already known (prevents YouTube 302 range-bound 403s!)
    if not total_bytes or total_bytes <= 0:
        probed_url, total_bytes = _resolve_redirect_and_size(dl_url, base_hdrs, 0)
        resolved_url = dl_url if ("range=" in probed_url.lower() or "redirect_counter=" in probed_url.lower()) else probed_url
    else:
        resolved_url = dl_url
    if not total_bytes or total_bytes <= 0:
        raise ValueError("Missing Content-Length")

    ssl_ctx = ssl.create_default_context()

    def _open_conn(parsed):
        is_https = parsed.scheme.lower() == "https"
        host = parsed.hostname
        port = parsed.port or (443 if is_https else 80)
        conn = (
            http.client.HTTPSConnection(host, port, timeout=25, context=ssl_ctx)
            if is_https
            else http.client.HTTPConnection(host, port, timeout=25)
        )
        return conn

    def _tune_sock(sock):
        if sock is None:
            return
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1048576)
        except Exception:
            pass

    # Tiny streams (<1.5MB) finish in 1 direct Range request (Range header bypasses YouTube 30KB/s throttling!)
    if total_bytes < 1536 * 1024:
        last_exc = None
        for attempt in range(4):
            written = 0
            cur_u = resolved_url
            try:
                with open(out_path, "wb") as f:
                    for _hop in range(5):
                        parsed = urllib.parse.urlparse(cur_u)
                        path_q = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
                        conn = _open_conn(parsed)
                        try:
                            conn.request("GET", path_q, headers={**base_hdrs, "Range": f"bytes=0-{total_bytes - 1}", "Connection": "close"})
                            _tune_sock(conn.sock)
                            resp = conn.getresponse()
                            if resp.status in (301, 302, 303, 307, 308):
                                loc = resp.getheader("Location")
                                resp.read()
                                if not loc:
                                    raise IOError("Redirect without Location")
                                cur_u = urllib.parse.urljoin(cur_u, loc)
                                continue
                            if resp.status not in (200, 206):
                                raise IOError(f"HTTP {resp.status}")
                            while True:
                                buf = resp.read(262144)
                                if not buf:
                                    break
                                f.write(buf)
                                written += len(buf)
                                if on_bytes:
                                    on_bytes(len(buf))
                            break
                        finally:
                            try:
                                conn.close()
                            except Exception:
                                pass
                if written == total_bytes:
                    return total_bytes
                last_exc = IOError(f"Short read {written}/{total_bytes}")
            except Exception as exc:
                last_exc = exc
            if written and on_bytes:
                on_bytes(-written)
            time.sleep(0.5 * (attempt + 1))
        raise last_exc or IOError("Small stream download failed")

    # Adaptive chunk sizing: big 8MB chunks for high throughput on large videos, smaller chunks for medium files & final tail
    if total_bytes < 16 * 1024 * 1024:
        chunk_size = min(chunk_size, 2 * 1024 * 1024)
    elif total_bytes < 64 * 1024 * 1024:
        chunk_size = min(chunk_size, 4 * 1024 * 1024)
    tail_threshold = max(chunk_size * 2, total_bytes // 7)
    tail_chunk_sz = min(chunk_size, 2 * 1024 * 1024)

    with open(out_path, "wb") as f:
        f.truncate(total_bytes)

    num_chunks = (total_bytes + chunk_size - 1) // chunk_size
    actual_workers = max(1, min(num_workers, num_chunks))
    next_offset = [0]
    shared_url = [resolved_url]
    offset_lock = threading.Lock()
    write_lock = threading.Lock()
    abort_evt = threading.Event()
    first_err = [None]
    use_pwrite = hasattr(os, "pwrite")
    fd_raw = os.open(out_path, os.O_RDWR | getattr(os, "O_BINARY", 0))

    def _write_at(pos, data):
        view = memoryview(data)
        if use_pwrite:
            while view:
                n = os.pwrite(fd_raw, view, pos)
                if n <= 0:
                    raise OSError("pwrite returned 0")
                pos += n
                view = view[n:]
        else:
            with write_lock:
                os.lseek(fd_raw, pos, os.SEEK_SET)
                while view:
                    n = os.write(fd_raw, view)
                    if n <= 0:
                        raise OSError("write returned 0")
                    view = view[n:]

    def _worker():
        cur_u = shared_url[0]
        parsed = urllib.parse.urlparse(cur_u)
        path_q = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
        conn = None

        def _close_conn():
            nonlocal conn
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
                conn = None

        try:
            while not abort_evt.is_set():
                with offset_lock:
                    start = next_offset[0]
                    if start >= total_bytes:
                        return
                    cur_csz = tail_chunk_sz if (total_bytes - start) <= tail_threshold else chunk_size
                    end = min(start + cur_csz - 1, total_bytes - 1)
                    next_offset[0] = end + 1
                    latest_u = shared_url[0]

                if conn is None and latest_u != cur_u:
                    cur_u = latest_u
                    parsed = urllib.parse.urlparse(cur_u)
                    path_q = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")

                expected = end - start + 1
                last_exc = None
                done_chunk = False
                for attempt in range(8):
                    if abort_evt.is_set():
                        return
                    written = 0
                    pending_report = 0
                    try:
                        if conn is None:
                            conn = _open_conn(parsed)
                        conn.request(
                            "GET",
                            path_q,
                            headers={**base_hdrs, "Range": f"bytes={start}-{end}", "Connection": "keep-alive"},
                        )
                        _tune_sock(conn.sock)
                        resp = conn.getresponse()
                        if resp.status in (301, 302, 303, 307, 308):
                            loc = resp.getheader("Location")
                            _close_conn()
                            if not loc:
                                raise IOError("Redirect without Location")
                            cur_u = urllib.parse.urljoin(cur_u, loc)
                            parsed = urllib.parse.urlparse(cur_u)
                            path_q = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
                            if "range=" not in cur_u.lower() and "redirect_counter=" not in cur_u.lower():
                                shared_url[0] = cur_u
                            continue
                        if resp.status != 206:
                            st_code = resp.status
                            _close_conn()
                            if st_code in (403, 404, 410, 502, 503) and cur_u != resolved_url:
                                # Reset stale CDN edge redirect back to original URL before retrying
                                cur_u = resolved_url
                                shared_url[0] = resolved_url
                                parsed = urllib.parse.urlparse(cur_u)
                                path_q = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
                            raise IOError(f"Expected HTTP 206, got {st_code}")
                        while True:
                            buf = resp.read(262144)
                            if not buf:
                                break
                            rem = expected - written
                            if rem <= 0:
                                break
                            if len(buf) > rem:
                                buf = buf[:rem]
                            _write_at(start + written, buf)
                            written += len(buf)
                            pending_report += len(buf)
                            if on_bytes and pending_report >= 524288:
                                on_bytes(pending_report)
                                pending_report = 0
                        if on_bytes and pending_report:
                            on_bytes(pending_report)
                            pending_report = 0
                        if resp.will_close:
                            _close_conn()
                        if written == expected:
                            done_chunk = True
                            break
                        _close_conn()
                        last_exc = IOError(f"Short read {written}/{expected}")
                    except Exception as exc:
                        if on_bytes and pending_report:
                            on_bytes(pending_report)
                            pending_report = 0
                        _close_conn()
                        last_exc = exc
                    if written and on_bytes:
                        on_bytes(-written)
                    time.sleep(min(3.2, 0.4 * (attempt + 1)))

                if not done_chunk:
                    if first_err[0] is None:
                        first_err[0] = last_exc or IOError(f"Chunk {start}-{end} failed")
                    abort_evt.set()
                    return
        finally:
            _close_conn()

    threads = [threading.Thread(target=_worker, daemon=True) for _ in range(actual_workers)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        os.close(fd_raw)

    if first_err[0] is not None:
        raise first_err[0]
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
            cleaned = re.sub(r"<[^>]+>", "", raw_ln).replace("\u200b", "")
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

    def _is_direct_sub_entry(ent):
        if not isinstance(ent, dict) or not ent.get("url"):
            return False
        proto = str(ent.get("protocol") or "").lower()
        u_low = str(ent.get("url") or "").lower()
        return ("m3u8" not in proto) and (".m3u8" not in u_low) and ("hls_timedtext_playlist" not in u_low)

    for idx, lg in enumerate(req_langs):
        entries = _pick_track(human_map, lg)
        # If no human track for this lang (e.g. 'vi') but a clean human English track exists, try human-timed &tlang=vi first!
        synth_human_tlang = []
        if not entries and auto_subs and lg != "en":
            en_human = _pick_track(human_map, "en")
            if en_human:
                for ent in en_human:
                    if _is_direct_sub_entry(ent) and (ent.get("ext") or "").lower() in ("srt", "vtt") and "tlang=" not in str(ent.get("url", "")).lower():
                        synth_human_tlang.append({**ent, "url": ent["url"] + f"&tlang={lg}"})
        auto_entries = _pick_track(auto_map, lg) if (not entries and auto_subs) else None
        if not entries and not synth_human_tlang and not auto_entries:
            continue
        # Prefer direct YouTube timedtext SRT (4x smaller, no rolling <c> tags), then direct VTT; skip HLS m3u8 playlists!
        candidates = []
        for src_list in (entries or [], synth_human_tlang, auto_entries or []):
            for pref_ext in ("srt", "vtt"):
                for ent in src_list:
                    if (ent.get("ext") or "").lower() == pref_ext and _is_direct_sub_entry(ent):
                        candidates.append(ent)
        if not candidates:
            continue
        if idx > 0:
            time.sleep(1.5)
        got_sub = False
        rate_limited = False
        for c_idx, chosen in enumerate(candidates):
            if rate_limited:
                break
            if c_idx > 0:
                time.sleep(1.5)
            for attempt in range(3):
                try:
                    rq = urllib.request.Request(
                        chosen["url"],
                        headers={
                            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
                            "Accept-Language": f"{lg},en-US;q=0.9,en;q=0.8",
                        }
                    )
                    with urllib.request.urlopen(rq, timeout=15) as rp:
                        raw = rp.read().decode("utf-8-sig", errors="replace").replace("\u200b", "")
                    if raw.lstrip().startswith("#EXTM3U"):
                        break
                    srt_body = raw.replace("\r\n", "\n").replace("\r", "\n").strip() + "\n" if (chosen.get("ext") or "").lower() == "srt" else _vtt_to_clean_srt(raw)
                    if srt_body and "-->" in srt_body:
                        out_sub = os.path.join(temp_dir, f"{prefix}{raw_title}.{lg}.srt")
                        with open(out_sub, "w", encoding="utf-8", newline="\n") as f:
                            f.write(srt_body)
                        saved.append(out_sub)
                        got_sub = True
                    break
                except urllib.error.HTTPError as he:
                    if he.code == 429:
                        if attempt < 2:
                            time.sleep(4.0 * (attempt + 1))
                            continue
                        rate_limited = True
                    break
                except Exception:
                    break
            if got_sub:
                break
    return saved


def _extract_yt_info_inprocess(url, fmt, sort_spec, base_flags, audio_mode, sub_langs="vi,en"):
    """Extract YouTube stream & VI/EN sub URLs in-process (zero nested Python subprocesses on iOS a-Shell)."""
    yt_dlp = _load_ytdlp_module()
    if yt_dlp is None:
        return None
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
        "allow_multiple_audio_streams": (audio_mode == "dual"),
        "format": fmt,
        "format_sort": [x.strip() for x in (sort_spec or "").split(",") if x.strip()],
    }
    i = 0
    while i < len(base_flags):
        tok = base_flags[i]
        if tok == "--cookies" and i + 1 < len(base_flags):
            ydl_opts["cookiefile"] = base_flags[i + 1]
            i += 2
            continue
        if tok == "--extractor-args" and i + 1 < len(base_flags):
            arg = base_flags[i + 1]
            if ":" in arg:
                ie_name, rest = arg.split(":", 1)
                ie_dict = ydl_opts.setdefault("extractor_args", {}).setdefault(ie_name, {})
                for kv in rest.split(";"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        ie_dict[k.strip()] = [x.strip() for x in v.split(",") if x.strip()]
            i += 2
            continue
        i += 1

    want_langs = tuple({x.strip().lower() for x in (sub_langs or "vi,en").split(",") if x.strip() and x.strip().lower() != "all"} | {"vi", "en"})

    def _slim_sub_entries(entries):
        out = []
        for e in (entries or []):
            u = e.get("url")
            ext = (e.get("ext") or "").lower()
            proto = str(e.get("protocol") or "").lower()
            if u and ext in ("srt", "vtt") and "m3u8" not in proto and ".m3u8" not in u.lower() and "hls_timedtext_playlist" not in u.lower():
                out.append({"ext": ext, "url": u, "protocol": proto})
        return out

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if not isinstance(info, dict):
            return None
        # Retain ONLY minimal fields (streams + direct srt/vtt sub URLs) so the huge raw YouTube JSON is freed immediately!
        slim_sub = {}
        slim_auto = {}
        for k, v in (info.get("subtitles") or {}).items():
            kl = k.lower()
            if any(kl == w or kl.startswith(w + "-") for w in want_langs) or len(slim_sub) < 6:
                ents = _slim_sub_entries(v)
                if ents:
                    slim_sub[k] = ents
        for k, v in (info.get("automatic_captions") or {}).items():
            kl = k.lower()
            if any(kl == w or kl.startswith(w + "-") for w in want_langs) or kl.endswith("-orig"):
                ents = _slim_sub_entries(v)
                if ents:
                    slim_auto[k] = ents
        req_fmts = info.get("requested_formats") or [info]
        slim_rf = []
        for rf in req_fmts:
            slim_rf.append({
                "protocol": rf.get("protocol"),
                "url": rf.get("url"),
                "http_headers": dict(rf.get("http_headers") or {}),
                "filesize": rf.get("filesize") or rf.get("filesize_approx") or 0,
                "ext": rf.get("ext"),
                "vcodec": rf.get("vcodec"),
                "acodec": rf.get("acodec"),
                "width": rf.get("width") or 0,
                "height": rf.get("height") or 0,
                "fps": rf.get("fps") or 0,
                "language": rf.get("language"),
                "format_note": rf.get("format_note"),
            })
        slim = {
            "title": info.get("title") or "video",
            "duration": float(info.get("duration") or 0),
            "requested_formats": slim_rf,
            "subtitles": slim_sub,
            "automatic_captions": slim_auto,
        }
        del info
        gc.collect()
        return slim
    except Exception:
        gc.collect()
        return None


def _try_parallel_yt_download(
    url, fmt, sort_spec, base_flags, ytdlp_cmd, job, prefix, audio_mode,
    sub_mode="none", sub_langs="vi,en", auto_subs=True,
    native_video=False, allow_uhd_transcode=False, direct_meta_out=None,
):
    """Extract direct HTTPS YouTube streams (~2s), download at full Wi-Fi speed, and single-pass package MP4 on iOS."""
    job["status"] = "downloading"
    job["progress"] = "Đang phân tích link YouTube (đa luồng)..."
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    info = None

    inproc_available = False
    if IS_IOS_ON_DEVICE:
        inproc_available = (_load_ytdlp_module() is not None)
        if inproc_available:
            info = _extract_yt_info_inprocess(url, fmt, sort_spec, base_flags, audio_mode, sub_langs=sub_langs)
            if info is None and "--cookies" not in base_flags:
                ck_fb = _get_valid_cookies_file()
                if ck_fb:
                    info = _extract_yt_info_inprocess(
                        url, fmt, sort_spec, [*base_flags, "--cookies", ck_fb], audio_mode, sub_langs=sub_langs
                    )

    # Never spawn a redundant nested `python yt-dlp` subprocess on iOS when in-process yt_dlp is already available
    if info is None and not inproc_available:
        dump_cmd = [*ytdlp_cmd, "--dump-single-json", "--no-playlist", "--no-warnings"]
        if audio_mode == "dual":
            dump_cmd.append("--audio-multistreams")
        dump_cmd.extend(["-f", fmt, "-S", sort_spec])
        i = 0
        while i < len(base_flags):
            tok = base_flags[i]
            if tok in ("--cookies", "--extractor-args", "--js-runtimes", "--impersonate", "--referer"):
                dump_cmd.extend([tok, base_flags[i + 1]])
                i += 2
                continue
            i += 1
        dump_cmd.append(url)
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

    if not isinstance(info, dict):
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
            "width": int(rf.get("width") or 0),
            "height": int(rf.get("height") or 0),
            "fps": float(rf.get("fps") or 0),
            "lang": (rf.get("language") or "").lower(),
            "note": (rf.get("format_note") or "").lower(),
        })
    if not streams:
        return None

    # Resolve exact Content-Length for any stream missing filesize
    for st in streams:
        if st["size"] <= 0:
            try:
                hdrs = {"User-Agent": "Mozilla/5.0"}
                for k, v in st["headers"].items():
                    if k.lower() not in ("range", "accept-encoding", "connection", "host"):
                        hdrs[k] = v
                resolved_u, sz = _resolve_redirect_and_size(st["url"], hdrs, 0)
                st["url"] = resolved_u
                st["size"] = sz
            except Exception:
                return None
        if st["size"] <= 0:
            return None

    # Order audio streams so VI is track 0 and EN is track 1 when dual audio
    v_streams = [s for s in streams if s["vcodec"] != "none"]
    a_streams = [s for s in streams if s["vcodec"] == "none" and s["acodec"] != "none"]
    if len(a_streams) >= 2:
        a_streams.sort(key=lambda s: (
            not (s["lang"].startswith("vi") or "vietnamese" in s["note"]),
            not (s["lang"].startswith("en") or "english" in s["note"]),
        ))
    ordered = v_streams + a_streams
    if not ordered:
        return None

    total_all = sum(s["size"] for s in ordered)
    duration_sec = float(info.get("duration") or 0)
    v0_pre = v_streams[0] if v_streams else ordered[0]
    v0_pre_vc = v0_pre["vcodec"]
    v0_pre_native = (
        any(v0_pre_vc.startswith(p) for p in ("avc1", "h264", "hev1", "hvc1", "hevc"))
        and (v0_pre["width"] == 0 or max(v0_pre["width"], v0_pre["height"]) <= 3840)
        and (v0_pre["height"] == 0 or min(v0_pre["width"], v0_pre["height"]) <= 2160)
    )
    if IS_IOS_ON_DEVICE:
        try:
            free_b = shutil.disk_usage(TEMP_DIR).free
            # Account for BOTH input part_paths AND output MP4 existing simultaneously during FFmpeg mux/encode
            if len(ordered) == 1 and v0_pre_native and sub_mode not in ("embed", "hardsub"):
                est_out_b = 0
            elif v0_pre_native:
                est_out_b = total_all
            else:
                est_bps = 16_000_000 if (v0_pre["width"] * v0_pre["height"] >= 5_800_000 and v0_pre["fps"] >= 45) else (12_000_000 if v0_pre["width"] * v0_pre["height"] >= 5_800_000 else 6_000_000)
                est_out_b = int(est_bps / 8 * max(duration_sec, 10)) + sum(a["size"] for a in a_streams)
            needed_b = total_all + est_out_b + (300 * 1024 * 1024)
            if free_b < needed_b:
                job["error"] = f"Bộ nhớ iPhone không đủ ({free_b / 1073741824:.1f} GB trống, cần ~{needed_b / 1073741824:.1f} GB). Hãy dọn Thùng rác trong Tệp!"
                return None
        except OSError:
            pass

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
    part_paths = [os.path.join(TEMP_DIR, f"{prefix}s{idx}.{st['ext']}") for idx, st in enumerate(ordered)]
    workers = 12 if IS_IOS_ON_DEVICE else 16
    chunk_sz = 8 * 1024 * 1024
    sub_box = [[]]
    sub_thread = None
    try:
        # Overlap subtitle downloads in the background so VI+EN subs add 0.0s to total download time!
        if sub_mode in ("embed", "hardsub"):
            def _fetch_subs_bg():
                try:
                    raw_s = _download_subs_from_yt_info(info, sub_langs, TEMP_DIR, prefix, raw_title, auto_subs=auto_subs)
                    sub_box[0] = _select_clean_sub_files(raw_s, sub_langs)
                except Exception:
                    sub_box[0] = []
            sub_thread = threading.Thread(target=_fetch_subs_bg, daemon=True)
            sub_thread.start()

        # Overlap audio tracks concurrently with the main video stream so dual-audio finishes in 0.0s extra wall time!
        if len(ordered) == 1:
            _parallel_download_url(
                ordered[0]["url"], ordered[0]["headers"], part_paths[0], ordered[0]["size"],
                on_bytes=_on_bytes, num_workers=workers, chunk_size=chunk_sz
            )
        else:
            aud_err = [None]
            def _dl_audios_bg():
                try:
                    for a_idx in range(1, len(ordered)):
                        st_a = ordered[a_idx]
                        _parallel_download_url(
                            st_a["url"], st_a["headers"], part_paths[a_idx], st_a["size"],
                            on_bytes=_on_bytes, num_workers=4, chunk_size=4 * 1024 * 1024
                        )
                except Exception as exc:
                    aud_err[0] = exc
            aud_thread = threading.Thread(target=_dl_audios_bg, daemon=True)
            aud_thread.start()
            _parallel_download_url(
                ordered[0]["url"], ordered[0]["headers"], part_paths[0], ordered[0]["size"],
                on_bytes=_on_bytes, num_workers=workers, chunk_size=chunk_sz
            )
            aud_thread.join()
            if aud_err[0] is not None:
                raise aud_err[0]

        dl_elapsed = max(0.1, time.time() - t0)
        job["dl_time_sec"] = round(dl_elapsed, 1)
        job["dl_speed_mbs"] = round((total_all / 1048576.0) / dl_elapsed, 1)

        downloaded_subs = []
        if sub_thread is not None:
            if sub_thread.is_alive():
                job["status"] = "converting"
                job["speed"] = ""
                job["eta"] = ""
                job["progress"] = "Đang hoàn tất phụ đề VI + EN..."
            sub_thread.join(timeout=25)
            downloaded_subs = list(sub_box[0])
            if direct_meta_out is not None:
                direct_meta_out["subs_checked"] = True

        # Free info dict completely before invoking FFmpeg (critical for 2GB RAM iPhone 8)
        info = None
        gc.collect()

        v0 = v_streams[0] if v_streams else ordered[0]
        v0_vc = v0["vcodec"]
        v0_w, v0_h, v0_fps = v0["width"], v0["height"], v0["fps"]
        is_native_v = (
            any(v0_vc.startswith(p) for p in ("avc1", "h264", "hev1", "hvc1", "hevc"))
            and (v0_w == 0 or max(v0_w, v0_h) <= 3840)
            and (v0_h == 0 or min(v0_w, v0_h) <= 2160)
        )
        all_aac = (
            all(a["ext"] in ("m4a", "mp4") or a["acodec"].startswith(("mp4a", "aac")) for a in a_streams)
            if a_streams
            else (v0["acodec"] == "none" or v0["acodec"].startswith(("mp4a", "aac")))
        )
        embed_subs_now = (sub_mode == "embed" and bool(downloaded_subs))

        is_uhd_v0 = ((v0_w or 0) * (v0_h or 0)) > (1920 * 1080 * 1.15)
        # === iOS SINGLE-PASS DIRECT-TO-GALLERY MP4 (ZERO intermediate .mkv, ZERO extra FFmpeg/ffprobe leaks!) ===
        if IS_IOS_ON_DEVICE and native_video and sub_mode != "hardsub" and (is_native_v or allow_uhd_transcode or not is_uhd_v0):
            final_mp4 = os.path.join(TEMP_DIR, f"{prefix}{raw_title}.mp4")
            tmp_mp4 = os.path.join(TEMP_DIR, f"{prefix}{raw_title}_iosdirect.mp4")

            # Fast zero-FFmpeg path: single already-compatible MP4 with no separate audio and no subs to embed
            if len(ordered) == 1 and is_native_v and v0["ext"] == "mp4" and (not embed_subs_now) and (not v0_vc.startswith("hev1")):
                if _verify_mp4_boxes(part_paths[0]):
                    os.replace(part_paths[0], final_mp4)
                    part_paths.clear()
                    if direct_meta_out is not None:
                        direct_meta_out.update({
                            "ready_mp4": True,
                            "v_codec": "hevc" if v0_vc.startswith(("hvc1", "hevc")) else "h264",
                            "a_codec": "aac" if v0["acodec"] != "none" else "",
                            "width": v0_w, "height": v0_h, "fps": v0_fps, "duration": duration_sec,
                            "audio_tracks": ["Tiếng Việt"] if v0["lang"].startswith("vi") else (["English"] if v0["lang"].startswith("en") else ["Default"]),
                        })
                    return final_mp4

            ffmpeg_exe = _get_ffmpeg_exe()
            needs_resize = (v0_w > 0 and v0_h > 0 and (min(v0_w, v0_h) > 2160 or max(v0_w, v0_h) > 3840))
            v_copy = is_native_v and not needs_resize
            # Skip +faststart rewrite for >64MB files on iOS to save 15-30s second-pass flash copy (local iOS Files/Gallery play moov-at-end instantly!)
            est_bytes = total_all if v_copy else int((18_000_000 if (v0_w * v0_h >= 5_800_000 and v0_fps >= 45) else 12_000_000) / 8 * max(duration_sec, 10))
            mov_flags = ["-movflags", "+faststart"] if est_bytes <= 67_108_864 else []

            def _build_direct_cmd(v_flags, include_subs):
                c = [ffmpeg_exe, "-y"]
                if not v_copy:
                    # Use 3 VP9/AV1 decoder threads (2 Monsoon + 1 Mistral cores on A11) for +30% faster 4K decode while staying under 2GB Jetsam
                    c.extend(["-threads", "3", "-filter_threads", "1", "-filter_complex_threads", "1"])
                for pp in part_paths:
                    c.extend(["-i", os.path.basename(pp)])
                if include_subs:
                    for sp in downloaded_subs:
                        c.extend(["-i", os.path.basename(sp)])
                c.extend(["-map", "0:v:0"])
                if v_streams and v_streams[0]["acodec"] != "none" and not a_streams:
                    c.extend(["-map", "0:a?"])
                for ai in range(len(a_streams)):
                    c.extend(["-map", f"{ai + 1}:a:0"])
                if include_subs:
                    sub_base = len(part_paths)
                    for si in range(len(downloaded_subs)):
                        c.extend(["-map", f"{sub_base + si}:0"])

                if v_copy:
                    c.extend(["-c:v", "copy"])
                    if v0_vc.startswith(("hev1", "hvc1", "hevc")):
                        c.extend(["-tag:v", "hvc1"])
                else:
                    c.extend(["-threads", "2"])
                    if needs_resize:
                        bounds = "2160:3840" if v0_h > v0_w else "3840:2160"
                        c.extend(["-vf", f"scale={bounds}:force_original_aspect_ratio=decrease:force_divisible_by=2"])
                    c.extend(v_flags)

                if a_streams or (v_streams and v_streams[0]["acodec"] != "none"):
                    if all_aac:
                        c.extend(["-c:a", "copy"])
                    else:
                        c.extend(["-c:a", "aac", "-b:a", "192k"])
                    for ai, ast in enumerate(a_streams):
                        lg = ast["lang"]
                        c.extend([f"-disposition:a:{ai}", "default" if ai == 0 else "0"])
                        if lg.startswith("vi") or (len(a_streams) >= 2 and audio_mode == "dual" and ai == 0 and lg in ("", "und")):
                            c.extend([f"-metadata:s:a:{ai}", "language=vie", f"-metadata:s:a:{ai}", "title=Tiếng Việt", f"-metadata:s:a:{ai}", "handler_name=Tiếng Việt"])
                        elif lg.startswith("en") or (len(a_streams) >= 2 and audio_mode == "dual" and ai == 1 and lg in ("", "und")):
                            c.extend([f"-metadata:s:a:{ai}", "language=eng", f"-metadata:s:a:{ai}", "title=English", f"-metadata:s:a:{ai}", "handler_name=English"])
                        else:
                            lbl = "Âm thanh gốc" if ai == 0 else f"Âm thanh phụ {ai + 1}"
                            c.extend([f"-metadata:s:a:{ai}", f"title={lbl}", f"-metadata:s:a:{ai}", f"handler_name={lbl}"])

                if include_subs:
                    c.extend(["-c:s", "mov_text"])
                    for si, sp in enumerate(downloaded_subs):
                        c.extend([f"-disposition:s:{si}", "default" if si == 0 else "0"])
                        slg = _sub_lang_from_filename(sp)
                        if slg == "vi":
                            c.extend([f"-metadata:s:s:{si}", "language=vie", f"-metadata:s:s:{si}", "title=Tiếng Việt", f"-metadata:s:s:{si}", "handler_name=Tiếng Việt"])
                        elif slg == "en":
                            c.extend([f"-metadata:s:s:{si}", "language=eng", f"-metadata:s:s:{si}", "title=English", f"-metadata:s:s:{si}", "handler_name=English"])

                c.extend([*mov_flags, "-max_muxing_queue_size", "512", os.path.basename(tmp_mp4)])
                return c

            if v_copy:
                attempts = [(["-c:v", "copy"], embed_subs_now)]
                if embed_subs_now:
                    attempts.append((["-c:v", "copy"], False))
            else:
                v_flag_sets = _ios_native_video_flags(ffmpeg_exe, v0_w, v0_h, fps=v0_fps, probe_encoders=False)
                attempts = [(opt, embed_subs_now) for opt in v_flag_sets]
                if embed_subs_now:
                    attempts.extend([(opt, False) for opt in v_flag_sets[:2]])

            for v_flags, inc_subs in attempts:
                if os.path.isfile(tmp_mp4):
                    try:
                        os.remove(tmp_mp4)
                    except OSError:
                        pass
                enc_lbl = "0s Copy" if v_copy else (v_flags[v_flags.index("-c:v") + 1] if "-c:v" in v_flags else "VideoToolbox")
                fps_tag = f" {int(round(v0_fps))}fps" if v0_fps >= 45 else ""
                res_tag = f"{v0_h}p{fps_tag}" if v0_h else "MP4"
                lbl = f"Đang đóng gói {res_tag} -> Gallery ({enc_lbl})"
                job["status"] = "converting"
                job["speed"] = ""
                job["eta"] = ""
                job["progress"] = lbl
                cmd_direct = _build_direct_cmd(v_flags, inc_subs)
                t_enc = time.time()
                rc = _run_ffmpeg_with_progress(cmd_direct, TEMP_DIR, duration_sec, job, lbl)
                if rc == 0 and os.path.isfile(tmp_mp4) and _verify_mp4_boxes(tmp_mp4):
                    job["enc_time_sec"] = round(max(0.1, time.time() - t_enc), 1)
                    os.replace(tmp_mp4, final_mp4)
                    if direct_meta_out is not None:
                        out_vc = ("hevc" if (v0_vc.startswith(("hev1", "hvc1", "hevc")) if v_copy else ("hevc" in enc_lbl)) else "h264")
                        track_names = []
                        for ai, ast in enumerate(a_streams):
                            lg = ast["lang"]
                            if lg.startswith("vi") or (len(a_streams) >= 2 and audio_mode == "dual" and ai == 0 and lg in ("", "und")):
                                track_names.append("Tiếng Việt")
                            elif lg.startswith("en") or (len(a_streams) >= 2 and audio_mode == "dual" and ai == 1 and lg in ("", "und")):
                                track_names.append("English")
                            else:
                                track_names.append(lg or ("Âm thanh gốc" if ai == 0 else f"Track {ai + 1}"))
                        if not track_names and v0["acodec"] != "none":
                            track_names = ["Default"]
                        out_w = (min(v0_w, 2160) if v0_h > v0_w else min(v0_w, 3840)) if needs_resize else v0_w
                        out_h = (min(v0_h, 3840) if v0_h > v0_w else min(v0_h, 2160)) if needs_resize else v0_h
                        direct_meta_out.update({
                            "ready_mp4": True,
                            "v_codec": out_vc,
                            "a_codec": "aac" if (a_streams or v0["acodec"] != "none") else "",
                            "width": out_w,
                            "height": out_h,
                            "fps": v0_fps,
                            "duration": duration_sec,
                            "audio_tracks": track_names,
                            "ios_encoder": enc_lbl,
                        })
                    return final_mp4
                if os.path.isfile(tmp_mp4):
                    try:
                        os.remove(tmp_mp4)
                    except OSError:
                        pass
                # Stop retrying slow alternate fallbacks if an encode ran >45s before failing
                if (time.time() - t_enc) > 45:
                    break
            # All single-pass gallery transcode attempts failed — do NOT discard the downloaded 4K streams and re-download via yt-dlp!
            # Fall through to 0s copy remux so run_phone_download_worker skips redundant 5GB re-downloads and handles fallback cleanly.
            if direct_meta_out is not None:
                direct_meta_out["transcode_failed"] = True

        job["status"] = "converting"
        job["speed"] = ""
        job["eta"] = ""
        job["progress"] = "Đang ghép hình & âm thanh VI+EN..."

        if len(ordered) == 1:
            merged_path = os.path.join(TEMP_DIR, f"{prefix}{raw_title}.{ordered[0]['ext']}")
            os.replace(part_paths[0], merged_path)
            part_paths.clear()
            return merged_path

        all_mp4_compat = (
            any(v0["vcodec"].startswith(p) for p in ("avc1", "h264", "hev1", "hvc1", "hevc"))
            and all_aac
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
        ff_cmd.extend(["-max_muxing_queue_size", "512" if IS_IOS_ON_DEVICE else "4096", merged_path])
        gc.collect()
        mr = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=600, creationflags=creationflags)
        if mr.returncode == 0 and os.path.isfile(merged_path) and os.path.getsize(merged_path) > 10000:
            return merged_path
        if os.path.isfile(merged_path):
            os.remove(merged_path)
        return None
    except Exception as exc:
        if IS_IOS_ON_DEVICE and job is not None and not job.get("error"):
            job["parallel_error"] = str(exc)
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
    # On iOS a-Shell, run yt-dlp in-process via yt_dlp.parse_options to avoid spawning a nested Python interpreter (prevents Jetsam OOM!)
    if IS_IOS_ON_DEVICE:
        yt_dlp = _load_ytdlp_module()
        if yt_dlp is not None:
            args = list(cmd)
            if len(args) >= 3 and args[1] == "-m" and args[2] == "yt_dlp":
                args = args[3:]
            elif len(args) >= 2 and (args[0] == sys.executable or "python" in os.path.basename(args[0]).lower()):
                bn = os.path.basename(args[1]).lower()
                if "yt-dlp" in bn or "yt_dlp" in bn or os.path.isfile(args[1]):
                    args = args[2:]
                else:
                    args = args[1:]
            elif args:
                args = args[1:]
            last_err = [""]

            class _SilentLogger:
                def debug(self, msg):
                    if msg:
                        _parse_ytdlp_progress(str(msg), job)

                def info(self, msg):
                    if msg:
                        _parse_ytdlp_progress(str(msg), job)

                def warning(self, msg):
                    pass

                def error(self, msg):
                    if msg:
                        last_err[0] = str(msg)

            def _prog_hook(d):
                st = d.get("status")
                if st == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    dl = d.get("downloaded_bytes") or 0
                    if total > 0:
                        job["status"] = "downloading"
                        job["progress"] = f"{min(99, int(dl * 100 / total))}%"
                    spd = d.get("speed")
                    if spd:
                        job["speed"] = f"{spd / 1048576.0:.1f}MiB/s"
                    eta = d.get("eta")
                    if eta is not None:
                        job["eta"] = f"{int(eta) // 60:02d}:{int(eta) % 60:02d}"
                elif st == "finished":
                    job["status"] = "converting"
                    job["speed"] = ""
                    job["eta"] = ""
                    job["progress"] = "Đang đóng gói chuẩn iPhone..."

            def _pp_hook(d):
                if d.get("status") == "started":
                    job["status"] = "converting"
                    job["speed"] = ""
                    job["eta"] = ""
                    job["progress"] = "Đang đóng gói chuẩn iPhone..."

            try:
                parsed = yt_dlp.parse_options(["--ignore-config", *args])
                ydl_opts = dict(parsed.ydl_opts)
                ydl_opts["logger"] = _SilentLogger()
                ydl_opts["progress_hooks"] = [_prog_hook]
                ydl_opts["postprocessor_hooks"] = [_pp_hook]
                ydl_opts["noprogress"] = True
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    rc = ydl.download(parsed.urls)
                gc.collect()
                return (int(rc or 0), last_err[0])
            except (Exception, SystemExit) as exc:
                gc.collect()
                return (1, last_err[0] or str(exc))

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
        "--buffer-size", "512K" if IS_IOS_ON_DEVICE else "1024K",
        "--concurrent-fragments", "8" if IS_IOS_ON_DEVICE else "16",
        "--http-chunk-size", "8M" if IS_IOS_ON_DEVICE else "10M",
        "--socket-timeout", "15" if CLOUD_MODE else "30",
        "--retries", "4" if CLOUD_MODE else "10",
        "--fragment-retries", "4" if CLOUD_MODE else "10",
        "--retry-sleep", "fragment:2" if CLOUD_MODE else "fragment:3",
        "--retry-sleep", "http:2" if CLOUD_MODE else "http:3",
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
        # Never use aria2c on Cloud or social platforms (IG/TikTok/FB/Douyin): aria2c strips curl_cffi TLS impersonation
        # and frequently fails on DASH audio streams, leaving unmerged silent video-only .f<id>.mp4 files!
        use_aria2 = bool(aria2_exe and not is_hls and is_yt and not CLOUD_MODE)
        if use_aria2:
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
                # Focus STRICTLY on studio-quality Tiếng Việt (Track 0, default) + English (Track 1, switchable in iPhone Files!)
                # Prioritize >=96kbps HTTPS m4a (128k 0s copy) -> >=96kbps HTTPS opus (128k->192k AAC) BEFORE 48k low m4a!
                fmt = (
                    f"{v}+ba[protocol^=http][ext=m4a][abr>=96][format_note!*=?DRC][language^=vi]+ba[protocol^=http][ext=m4a][abr>=96][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[protocol^=http][abr>=96][format_note!*=?DRC][language^=vi]+ba[protocol^=http][abr>=96][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC][language^=vi]+ba[protocol^=http][ext=m4a][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[ext=m4a][format_note!*=?DRC][language^=vi]+ba[ext=m4a][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[format_note!*=?DRC][language^=vi]+ba[format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[ext=m4a][language^=vi]+ba[ext=m4a][language^=en]/"
                    f"{v}+ba[language^=vi]+ba[language^=en]/"
                    f"{v}+ba[protocol^=http][ext=m4a][abr>=96][format_note!*=?DRC][language^=vi]/"
                    f"{v}+ba[protocol^=http][abr>=96][format_note!*=?DRC][language^=vi]/"
                    f"{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC][language^=vi]/"
                    f"{v}+ba[format_note!*=?DRC][language^=vi]/"
                    f"{v}+ba[protocol^=http][ext=m4a][abr>=96][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[format_note!*=?DRC][language^=en]/"
                    f"{v}+ba[protocol^=http][ext=m4a][abr>=96][format_note!*=?DRC]/"
                    f"{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC]/"
                    f"{v}+ba[ext=m4a][format_note!*=?DRC]/"
                    f"{v}+ba/{b}"
                )
                cmd.append("--audio-multistreams")
            elif is_yt and audio_mode == "vi":
                fmt = f"{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC][language^=vi]/{v}+ba[format_note!*=?DRC][language^=vi]/{v}+ba[language^=vi]/{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC]/{v}+ba/{b}"
            elif is_yt and audio_mode == "original":
                fmt = f"{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC][format_note*=original]/{v}+ba[format_note!*=?DRC][format_note*=original]/{v}+ba[format_note*=original]/{v}+ba[language^=en]/{v}+ba[protocol^=http][ext=m4a][format_note!*=?DRC]/{v}+ba/{b}"
            elif any(k in u_low for k in ("facebook.com", "fb.watch", "fb.com")):
                # On Facebook, prefer >=720p DASH + audio, otherwise pick progressive 'hd' (width=None) over 360p/540p DASH!
                fmt = f"{v}[width>=720][height>=720]+ba/b[format_id=hd]/{v}+ba/{b}"
            else:
                fmt = f"{v}+ba/{b}"

            raw_fmt = fmt
            eff_h = max_h or cloud_yt_cap or (2160 if native_video else None)
            res_key = f"res:{eff_h}" if eff_h else "res"
            uhd_target = quality in ("max", "2160", "1440")
            fast_4k60_gallery = bool(options.get("fast_4k60_gallery", False))
            if native_video:
                if is_yt:
                    if fast_4k60_gallery or (IS_IOS_ON_DEVICE and allow_uhd_transcode):
                        # Option [9]: 4K > 1440p > 1080p, 60fps > 30fps, direct HTTPS > m3u8, SDR > HDR10, avc1/hevc > vp9 > av01, m4a > opus
                        sort_spec = f"{res_key},fps,proto,hdr:sdr,vcodec:h264,aext:m4a,br,size"
                    else:
                        sort_spec = f"{res_key},vcodec:h264,fps,hdr:sdr,proto,aext:m4a,br,size"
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

        frag_stream_re = re.compile(r"\.f[0-9A-Za-z_-]+\.(?:mp4|m4a|webm|mkv|ts|mov)$", re.I)

        def _collect_finished_media(run_rc, pfx=prefix):
            matches = glob.glob(os.path.join(TEMP_DIR, f"{pfx}*"))
            if run_rc != 0:
                # Never return unmerged silent video-only fragments (e.g. .f12345.mp4) when yt-dlp failed before merge!
                for fp in matches:
                    bn = os.path.basename(fp)
                    if frag_stream_re.search(bn) or bn.endswith((".part", ".ytdl", ".temp")):
                        try:
                            os.remove(fp)
                        except OSError:
                            pass
                return []
            clean = [
                f for f in matches
                if not f.endswith((".part", ".ytdl", ".temp", ".webp", ".jpg", ".png"))
                and not f.lower().endswith(sub_exts)
            ]
            if quality not in audio_qualities:
                merged = [f for f in clean if not frag_stream_re.search(os.path.basename(f))]
                if merged:
                    return merged
            return clean

        used_parallel = False
        direct_meta = {}
        finished_media = []
        last_err = ""
        if is_yt and not is_hls and not use_aria2 and quality not in audio_qualities:
            p_path = _try_parallel_yt_download(
                url, fmt, sort_spec, base_flags, ytdlp_cmd, job, prefix, audio_mode,
                sub_mode=sub_mode, sub_langs=sub_langs, auto_subs=auto_subs,
                native_video=native_video, allow_uhd_transcode=allow_uhd_transcode,
                direct_meta_out=direct_meta,
            )
            if p_path and os.path.isfile(p_path):
                finished_media = [p_path]
                used_parallel = True

        if not finished_media and not job.get("error"):
            _rc, last_err = _run_ytdlp_stream(cmd, job)
            finished_media = _collect_finished_media(_rc)

        if not finished_media and not is_yt and use_aria2 and not is_hls:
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
            finished_media = _collect_finished_media(_rc_fb)

        if not finished_media and is_yt and not job.get("error"):
            fallback_cmd = []
            skip_next = False
            for tok in cmd[:-1]:
                if skip_next:
                    skip_next = False
                    continue
                if tok in ("--cookies", "--downloader", "--downloader-args"):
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
            finished_media = _collect_finished_media(_rc2)

        if not finished_media and is_yt and CLOUD_MODE:
            fallback_cmd3 = []
            skip_next = False
            for tok in cmd[:-1]:
                if skip_next:
                    skip_next = False
                    continue
                if tok in ("--downloader", "--downloader-args"):
                    skip_next = True
                    continue
                if tok.startswith("youtube:player_client="):
                    fallback_cmd3.append("youtube:player_client=tv,web_embedded,web_safari,mweb")
                else:
                    fallback_cmd3.append(tok)
            fallback_cmd3.append(url)
            _rc3, err3 = _run_ytdlp_stream(fallback_cmd3, job)
            if err3:
                last_err = err3
            finished_media = _collect_finished_media(_rc3)

        sub_files = [
            f for f in glob.glob(os.path.join(TEMP_DIR, f"{prefix}*"))
            if f.lower().endswith(sub_exts)
        ]

        # Step 1b: Only call yt-dlp for human subs if parallel downloader did not already check/fetch them
        if finished_media and used_parallel and (not direct_meta.get("subs_checked")) and sub_mode in ("embed", "hardsub") and not sub_files:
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

        # Step 2 (Safe auto-sub backfill): skip redundant extra yt-dlp calls when parallel iOS JSON already checked VI+EN subs
        if finished_media and is_yt and (not (IS_IOS_ON_DEVICE and direct_meta.get("subs_checked"))) and sub_mode in ("embed", "hardsub") and auto_subs:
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
            # Audio-loss safety net: if downloaded video unexpectedly has 0 audio tracks (e.g. a video-only DASH pick),
            # retry once with an audio-guaranteed selector before accepting a silent video!
            if quality not in audio_qualities and not is_hls and not direct_meta.get("ready_mp4"):
                _tv, _ta, _, _, _ = _probe_media_info(target)
                if _tv and not _ta:
                    aud_prefix = f"vu_{job_id}_audfix_"
                    aud_tpl = os.path.join(TEMP_DIR, f"{aud_prefix}%(title).70B.%(ext)s")
                    aud_flags = list(base_flags)
                    aud_flags[aud_flags.index("-o") + 1] = aud_tpl
                    aud_fmt = "bv+ba[acodec!=none]/b[acodec!=none]/bv*+ba/b/best"
                    job.update(status="downloading", progress="Đang kiểm tra & bổ sung luồng âm thanh...")
                    aud_cmd = [
                        *ytdlp_cmd, "-f", aud_fmt, "-S", sort_spec,
                        "--merge-output-format", "mp4/mkv", *aud_flags, url,
                    ]
                    aud_rc, _ = _run_ytdlp_stream(aud_cmd, job)
                    aud_cands = _collect_finished_media(aud_rc, pfx=aud_prefix)
                    if aud_cands:
                        _av, _aa, _, _, _ = _probe_media_info(aud_cands[0])
                        if _aa:
                            try:
                                os.remove(target)
                            except OSError:
                                pass
                            target = aud_cands[0]
                            prefix = aud_prefix
                        else:
                            for ac in aud_cands:
                                try:
                                    os.remove(ac)
                                except OSError:
                                    pass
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

            if quality not in audio_qualities and not direct_meta.get("ready_mp4") and not direct_meta.get("transcode_failed"):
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
            if direct_meta.get("ready_mp4"):
                v_c = direct_meta.get("v_codec") or "hevc"
                a_c = direct_meta.get("a_codec") or "aac"
                w_px = int(direct_meta.get("width") or 0)
                h_px = int(direct_meta.get("height") or 0)
                _dur = float(direct_meta.get("duration") or 0)
                if direct_meta.get("fps"):
                    job["video_fps"] = round(float(direct_meta["fps"]), 1)
                if direct_meta.get("ios_encoder"):
                    job["ios_encoder"] = direct_meta["ios_encoder"]
            else:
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

            if direct_meta.get("ready_mp4") and direct_meta.get("audio_tracks"):
                job["audio_tracks"] = list(direct_meta["audio_tracks"])
            else:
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
            fps_val = float(job.get("video_fps") or 0)
            fps_sfx = f" @ {int(round(fps_val))}fps" if fps_val >= 20 else ""
            job["video_resolution"] = (f"{w_px}×{h_px}{fps_sfx}" if (w_px and h_px) else (f"{h_px}p{fps_sfx}" if h_px else ""))
            job["video_codec"] = v_c
            job["audio_codec"] = a_c
            job["file_url"] = f"/api/get_temp_file/{urllib.parse.quote(fname)}"
            job["view_url"] = f"/api/view_video/{urllib.parse.quote(fname)}"
        else:
            err_msg = job.get("error") or last_err or job.get("parallel_error") or "Không tải được video từ liên kết này"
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
            disk_free_gb = None
            trash_gb = None
            if IS_IOS_ON_DEVICE:
                try:
                    disk_free_gb = round(shutil.disk_usage(TEMP_DIR).free / 1073741824.0, 1)
                    t_dir = os.path.expanduser("~/Documents/.Trash")
                    if os.path.isdir(t_dir):
                        tb = 0
                        for _r, _, _fs in os.walk(t_dir):
                            for _fn in _fs:
                                try:
                                    tb += os.path.getsize(os.path.join(_r, _fn))
                                except OSError:
                                    pass
                        trash_gb = round(tb / 1073741824.0, 1)
                except Exception:
                    pass
            payload = {
                "status": "ok" if (port or CLOUD_MODE or IS_IOS_ON_DEVICE) else "pc_only",
                "app": "VU DOWNLOADER FINAL",
                "version": "6.0.0",
                "edition": (
                    "iPhone a-Shell GUI (Mục [9] 4K60)"
                    if IS_IOS_ON_DEVICE
                    else ("Cloud 24/7 Standalone" if CLOUD_MODE else "PC Turbo + iPhone Liquid Glass")
                ),
                "cloud_mode": CLOUD_MODE and (not IS_IOS_ON_DEVICE),
                "ios_on_device": IS_IOS_ON_DEVICE,
                "bridge_connected": bool(port),
                "bridge_port": port,
                "aria2_enabled": bool(_find_aria2_exe()),
                "cookies_set": has_ck,
                "ytdlp_version": ytdlp_ver,
                "disk_free_gb": disk_free_gb,
                "trash_gb": trash_gb,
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
                "force_ios_4k": bool(data.get("force_ios_4k", False)),
                "fast_4k60_gallery": bool(data.get("fast_4k60_gallery", False)),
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

        if self.path == "/api/delete_file":
            fname = os.path.basename((data.get("name") or "").strip())
            if not fname or fname in (".", ".."):
                resp = json.dumps({"status": "error", "message": "Tên file không hợp lệ"}).encode("utf-8")
                self._cors(400)
            else:
                target = os.path.normpath(os.path.join(TEMP_DIR, fname))
                base_dir = os.path.normpath(TEMP_DIR)
                if target.startswith(base_dir + os.sep) and os.path.isfile(target):
                    try:
                        os.remove(target)
                        resp = json.dumps({"status": "success", "deleted": fname}).encode("utf-8")
                        self._cors(200)
                    except OSError as exc:
                        resp = json.dumps({"status": "error", "message": str(exc)}).encode("utf-8")
                        self._cors(500)
                else:
                    resp = json.dumps({"status": "error", "message": "Không tìm thấy file trong thư mục tải"}).encode("utf-8")
                    self._cors(404)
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
                info = None
                u_low = url.lower()
                if IS_IOS_ON_DEVICE:
                    yt_dlp = _load_ytdlp_module()
                    if yt_dlp is not None:
                        ydl_opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 20}
                        if "youtube.com" in u_low or "youtu.be" in u_low:
                            ydl_opts["extractor_args"] = {"youtube": {"player_client": ["visionos", "android_vr"]}}
                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            info = ydl.extract_info(url, download=False)
                        gc.collect()
                if info is None:
                    ytdlp_cmd = _ytdlp_cmd()
                    deno_exe = _find_deno_exe()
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
                if isinstance(info, dict):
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
