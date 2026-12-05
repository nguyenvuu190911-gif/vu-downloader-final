"""
VU DOWNLOADER FINAL v6.1 — iPhone On-Device Edition (App Store: a-Shell / a-Shell mini)
Chay doc lap bang mang 4G/Wi-Fi cua iPhone HOAC tu dong nho GPU PC neu cung Wi-Fi!

- Co PC cung Wi-Fi: [1] Tu dong tai 4K/60fps + PC GPU encode MP4 Camera Roll chi ~1-3 phut!
- Tat PC (iPhone doc lap):
    [1] Nhanh 0s chuan Tep & Camera Roll (.mp4 ~1-2 phut, khong treo CPU!)
    [2] Dung 4K/60fps nguyen ban 0s (~2 phut, xem VLC/Outplayer!)
    python vu_ios.py

Che do Web giao dien giong App (http://127.0.0.1:7788/):
    python vu_ios.py --web

Luu IP PC neu doi mang Wi-Fi:
    python vu_ios.py --pc 192.168.1.50

Giu ban goc VP9/AV1 cho app ngoai (VLC / Outplayer — KHONG luu duoc Camera Roll):
    python vu_ios.py --vlc

Cap nhat code & yt-dlp nightly moi nhat tu Cloud:
    python vu_ios.py --update
"""
import gc
import importlib.util
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid

OUT_DIR = os.path.expanduser("~/Documents/VuDownloads")
PWA_DIR = os.path.expanduser("~/Documents/vu_pwa")
PC_HOST_FILE = os.path.join(PWA_DIR, "pc_host.json")
DEFAULT_PC_HOSTS = ("http://192.168.11.2:7788", "http://DESKTOP-HP71OCG.local:7788")
BASE_URL = "https://vu-downloader-final.onrender.com"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(PWA_DIR, exist_ok=True)


def _normalize_pc_origin(raw):
    val = (raw or "").strip().rstrip("/")
    if not val:
        return ""
    if not val.startswith(("http://", "https://")):
        val = "http://" + val
    parsed = urllib.parse.urlparse(val)
    if parsed.port is None:
        val = f"{parsed.scheme}://{parsed.netloc}:7788"
    return val


def _save_pc_host(raw):
    origin = _normalize_pc_origin(raw)
    if not origin:
        return ""
    hosts = [origin] + [h for h in _pc_candidate_urls() if h != origin]
    try:
        with open(PC_HOST_FILE, "w", encoding="utf-8") as f:
            json.dump({"hosts": hosts[:5]}, f, indent=2)
    except OSError:
        pass
    return origin


def _pc_candidate_urls():
    seen = []
    try:
        if os.path.isfile(PC_HOST_FILE):
            with open(PC_HOST_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for item in data.get("hosts", []):
                norm = _normalize_pc_origin(item)
                if norm and norm not in seen:
                    seen.append(norm)
    except Exception:
        pass
    for item in DEFAULT_PC_HOSTS:
        norm = _normalize_pc_origin(item)
        if norm and norm not in seen:
            seen.append(norm)
    return seen


def _find_pc_gpu_server():
    """Return active PC LAN URL if Vu Downloader Final is reachable on Wi-Fi, else None."""
    if "--no-pc" in sys.argv:
        return None
    for base in _pc_candidate_urls():
        try:
            req = urllib.request.Request(f"{base}/api/ping")
            with urllib.request.urlopen(req, timeout=0.8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if data.get("status") == "ok" and not data.get("cloud_mode") and not data.get("ios_on_device"):
                return base
        except Exception:
            continue
    return None


def _stream_download_file(full_url, dest_path, label="Tai ve iPhone"):
    tmp_path = dest_path + ".part"
    req = urllib.request.Request(full_url)
    with urllib.request.urlopen(req, timeout=120) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        last_pct = -5
        with open(tmp_path, "wb") as out:
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total > 0:
                    pct = int((done / total) * 100)
                    if pct >= last_pct + 5 or pct == 100:
                        print(f"  [{label}] {pct}% ({done / 1048576:.1f}/{total / 1048576:.1f} MB)", flush=True)
                        last_pct = pct
    os.replace(tmp_path, dest_path)


def _run_via_pc_gpu(pc_url, url, quality, options):
    """Run 4K download + GPU encode on PC over Wi-Fi, then save MP4 (+SRT) into iPhone VuDownloads."""
    payload = json.dumps({
        "url": url,
        "quality": quality,
        "native_video": not options.get("original_video", False),
        "fast_0s": bool(options.get("fast_0s", False)),
        "original_video": bool(options.get("original_video", False)),
        "allow_uhd_transcode": True,
        "dual_audio": bool(options.get("dual_audio", False)),
        "audio_mode": options.get("audio_mode", "dual"),
        "sub_mode": options.get("sub_mode", "embed"),
        "sub_langs": options.get("sub_langs", "vi,en"),
        "sub_format": options.get("sub_format", "srt"),
        "auto_subs": bool(options.get("auto_subs", True)),
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{pc_url}/api/prepare_phone_download",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        init_res = json.loads(resp.read().decode("utf-8"))
    if init_res.get("status") != "success" or not init_res.get("job_id"):
        return None

    job_id = init_res["job_id"]
    t0 = time.time()
    last_line = ""
    while True:
        with urllib.request.urlopen(f"{pc_url}/api/job_status?id={job_id}", timeout=15) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        st = j.get("status", "...")
        if st in ("done", "error", "not_found"):
            break
        spd = j.get("speed", "") if st == "downloading" else ""
        line = f"  [PC GPU · {time.time() - t0:5.1f}s] {st} · {j.get('progress', '')} {spd}".strip()
        if line != last_line:
            print(line, flush=True)
            last_line = line
        time.sleep(1.2)

    if j.get("status") != "done" or not j.get("file_url"):
        return j

    fname = j.get("filename") or f"video_{job_id}.mp4"
    dest = os.path.join(OUT_DIR, fname)
    if os.path.exists(dest):
        stem, ext = os.path.splitext(dest)
        dest = f"{stem} ({job_id}){ext}"
    print(f"  Dang chep tu PC GPU sang iPhone VuDownloads ({os.path.basename(dest)})...", flush=True)
    _stream_download_file(f"{pc_url}{j['file_url']}", dest, label="PC -> iPhone")
    j["filename"] = os.path.basename(dest)
    j["file_size"] = os.path.getsize(dest) if os.path.isfile(dest) else j.get("file_size", 0)

    if j.get("sub_file_url") and j.get("sub_filename"):
        sub_dest = os.path.join(OUT_DIR, j["sub_filename"])
        try:
            _stream_download_file(f"{pc_url}{j['sub_file_url']}", sub_dest, label="Sub -> iPhone")
        except Exception:
            pass
    return j


def _clean_url(raw):
    m = re.search(r'(https?://[^\s]+)', (raw or "").strip())
    return m.group(1).rstrip('/?,.;:!)]}“’”"\'') if m else (raw or "").strip()


def _read_clipboard_url():
    try:
        r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2)
        if r.returncode == 0 and "http" in (r.stdout or "").lower():
            return _clean_url(r.stdout)
    except Exception:
        pass
    return ""


NIGHTLY_ZIP_URL = "https://github.com/yt-dlp/yt-dlp-nightly-builds/releases/latest/download/yt-dlp"
YTDLP_ZIP_PATH = os.path.join(PWA_DIR, "yt-dlp")


def _read_zipapp_version(path):
    try:
        import zipfile
        with zipfile.ZipFile(path) as zf:
            txt = zf.read("yt_dlp/version.py").decode("utf-8", errors="ignore")
            m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", txt)
            return m.group(1) if m else ""
    except Exception:
        return ""


def _ensure_ytdlp(force_upgrade=False):
    cur_ver = _read_zipapp_version(YTDLP_ZIP_PATH) if os.path.isfile(YTDLP_ZIP_PATH) else ""
    parts = tuple(int(x) for x in cur_ver.split(".")[:3] if x.isdigit())
    need_zip = force_upgrade or (not cur_ver) or (len(parts) < 3) or (parts < (2026, 11, 24))
    if need_zip:
        print(f"Dang tai/cap nhat yt-dlp nightly cho 4K/2K (hien tai: {cur_ver or 'chua co'})...")
        tmp_zip = YTDLP_ZIP_PATH + ".tmp"
        r = subprocess.run(["curl", "-fsSL", NIGHTLY_ZIP_URL, "-o", tmp_zip], check=False)
        if r.returncode == 0 and os.path.isfile(tmp_zip) and os.path.getsize(tmp_zip) > 1000000:
            os.replace(tmp_zip, YTDLP_ZIP_PATH)
            cur_ver = _read_zipapp_version(YTDLP_ZIP_PATH)
        elif os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except Exception:
                pass
    if not os.path.isfile(YTDLP_ZIP_PATH) and importlib.util.find_spec("yt_dlp") is None:
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"], check=False)
    return cur_ver or "site-packages"


def _sync_pwa_bundle(force=False):
    srv_path = os.path.join(PWA_DIR, "server.py")
    idx_path = os.path.join(PWA_DIR, "index.html")
    if not (force or (not os.path.isfile(srv_path)) or (not os.path.isfile(idx_path))):
        return srv_path
    print("Dang dong bo engine VU DOWNLOADER moi nhat ve iPhone...")
    for fname in ("server.py", "index.html", "manifest.json", "sw.js"):
        subprocess.run(["curl", "-fsSL", f"{BASE_URL}/{fname}", "-o", os.path.join(PWA_DIR, fname)], check=False)
    os.makedirs(os.path.join(PWA_DIR, "icons"), exist_ok=True)
    for ic in ("icon-192.png", "icon-512.png", "apple-touch-icon.png", "vu_face.png"):
        subprocess.run(["curl", "-fsSL", f"{BASE_URL}/icons/{ic}", "-o", os.path.join(PWA_DIR, "icons", ic)], check=False)
    if force:
        subprocess.run(["curl", "-fsSL", f"{BASE_URL}/vu_ios.py", "-o", os.path.abspath(__file__)], check=False)
    return srv_path


def _sync_sibling_bundle(force_upd=False):
    """Prevent stale vu_pwa/server.py shadowing a newer server.py placed next to vu_ios.py (e.g. via USB/Files)."""
    if force_upd:
        return
    sibling_dir = os.path.dirname(os.path.abspath(__file__))
    if os.path.normcase(sibling_dir) == os.path.normcase(PWA_DIR):
        return
    for fname in ("server.py", "index.html", "sw.js"):
        src = os.path.join(sibling_dir, fname)
        dst = os.path.join(PWA_DIR, fname)
        try:
            if os.path.isfile(src) and (
                (not os.path.isfile(dst))
                or (os.path.getmtime(src) > os.path.getmtime(dst) + 1.0)
                or (os.path.getsize(src) != os.path.getsize(dst) and os.path.getmtime(src) >= os.path.getmtime(dst) - 2.0)
            ):
                shutil.copy2(src, dst)
        except OSError:
            pass


def _load_server_engine():
    os.environ["VU_IOS_ON_DEVICE"] = "1"
    force_upd = ("--update" in sys.argv)
    _sync_pwa_bundle(force=force_upd)
    _sync_sibling_bundle(force_upd=force_upd)
    if PWA_DIR not in sys.path:
        sys.path.insert(0, PWA_DIR)
    import server as vu_srv
    return vu_srv


def _prompt_custom_options():
    print("\n--- TUY CHINH CHI TIET ---")
    print("Chat luong: [1] Max (4K/2K) | [2] 1080p FHD | [3] 720p | [4] 480p")
    print("Audio/Sub:  [5] MP3 320k    | [6] M4A       | [7] FLAC | [8] Chi File Sub")
    q_map = {"1": "max", "2": "1080", "3": "720", "4": "480", "5": "mp3", "6": "m4a", "7": "flac", "8": "sub"}
    qc = (input("Chon muc (mac dinh 2 - 1080p): ").strip() or "2")
    quality = q_map.get(qc, "1080")

    audio_mode = "dual"
    sub_mode = "embed"
    sub_langs = "vi,en"
    sub_format = "srt"

    if quality not in ("mp3", "m4a", "flac", "wav", "sub"):
        print("\nGiong noi (YouTube):")
        print("  [1] Song ngu 2 track: Tieng Viet mac dinh + Anh goc [Mac dinh]")
        print("  [2] Chi Tieng Viet long tieng (1 track)")
        print("  [3] Chi Giong goc (1 track)")
        ac = input("Chon giong (mac dinh 1): ").strip() or "1"
        audio_mode = {"1": "dual", "2": "vi", "3": "original"}.get(ac, "dual")

        print("\nPhu de:")
        print("  [1] Nhung vao MP4 (bat/tat duoc) + File .srt roi [Mac dinh]")
        print("  [2] In cung sub len video (Hardsub)")
        print("  [3] Tat phu de")
        sc = input("Chon sub (mac dinh 1): ").strip() or "1"
        sub_mode = {"1": "embed", "2": "hardsub", "3": "none"}.get(sc, "embed")

    if quality == "sub" or sub_mode in ("embed", "hardsub"):
        if quality == "sub":
            sub_mode = "only"
        custom_l = input("Ngon ngu sub (mac dinh vi,en - go 'all' de lay tat): ").strip()
        if custom_l:
            sub_langs = custom_l
        sf = input("Dinh dang sub [srt/vtt/ass] (mac dinh srt): ").strip().lower()
        if sf in ("srt", "vtt", "ass"):
            sub_format = sf

    return quality, {
        "dual_audio": (audio_mode == "dual"),
        "audio_mode": audio_mode,
        "sub_mode": sub_mode,
        "sub_langs": sub_langs,
        "sub_format": sub_format,
        "auto_subs": True,
    }


def _cleanup_stale_temps():
    for d in (OUT_DIR, os.path.join(PWA_DIR, "temp")):
        if not os.path.isdir(d):
            continue
        try:
            for fn in os.listdir(d):
                if (
                    re.match(r"^vu_[0-9a-f]{8}_", fn)
                    or fn.startswith("_bench_")
                    or (fn.startswith("vu_") and fn.endswith((".part", "_ioscompat.mp4", "_iosdirect.mp4", ".mkv", ".ytdl", ".srt", ".vtt", ".ass", ".m4a", ".webm")))
                ):
                    fp = os.path.join(d, fn)
                    if os.path.isfile(fp):
                        os.remove(fp)
        except Exception:
            pass


def _print_ios_storage_banner():
    try:
        free_gb = shutil.disk_usage(OUT_DIR).free / 1073741824.0
        trash_dir = os.path.expanduser("~/Documents/.Trash")
        trash_b = 0
        if os.path.isdir(trash_dir):
            for root, _, files in os.walk(trash_dir):
                for fn in files:
                    try:
                        trash_b += os.path.getsize(os.path.join(root, fn))
                    except OSError:
                        pass
        trash_gb = trash_b / 1073741824.0
        print(f"  Bo nho trong iPhone: {free_gb:.1f} GB")
        if trash_gb >= 1.0:
            print(f"  [!] Thung rac Files (.Trash) dang giu {trash_gb:.1f} GB! Neu thieu dung luong 4K, mo Tep -> Duyet -> Da xoa gan day -> Xoa tat ca.")
    except Exception:
        pass


def _print_result_summary(j, dt):
    if j.get("status") == "done":
        mb = round((j.get("file_size") or 0) / (1024 * 1024), 1)
        print("\n" + "=" * 52)
        result = "DA TAI BAN GOC" if j.get("photos_compatible") is False else "XONG"
        print(f"{result} TRONG {dt:.1f}s!")
        if j.get("dl_time_sec"):
            enc_part = f" | Dong goi: {j['enc_time_sec']}s" if j.get("enc_time_sec") else ""
            print(f"  Time:  Tai {j['dl_time_sec']}s ({j.get('dl_speed_mbs', 0)} MB/s){enc_part}")
        print(f"  File:  {j.get('filename')} ({mb} MB)")
        if j.get("video_resolution"):
            print(f"  Chuan: {j.get('video_resolution')} | {j.get('video_codec')}/{j.get('audio_codec')}")
        if j.get("audio_tracks"):
            print(f"  Audio: {', '.join(j['audio_tracks'])}")
        subs = j.get("sub_filenames") or ([j["sub_filename"]] if j.get("sub_filename") else [])
        if subs:
            print(f"  Sub:   {', '.join(subs)}")
        print("  Vi tri: Tep (Files) -> Tren iPhone -> a-Shell -> VuDownloads")
        if j.get("photos_compatible") is True:
            print("  Files: Mo video -> cham bieu tuong Audio/CC de doi Tieng Viet <-> English.")
            print("  Gallery: Mo Tep -> Chia se -> Luu video.")
            if j.get("original_filename"):
                print(f"  Ban goc {j.get('original_resolution')}: {j['original_filename']}")
        elif j.get("photos_compatible") is False:
            print("  Chua tao duoc ban tuong thich Kho Anh. Ban goc da duoc giu trong Tep.")
            for error in j.get("conversion_errors", []):
                print(f"  FFmpeg: {error}")
        elif (j.get("video_codec") or "").lower() in ("vp9", "av1", "av01"):
            print("  Mo ban goc bang trinh phat ho tro VP9/AV1, vi du VLC / Outplayer.")
        print("=" * 52)
    else:
        print(f"\n[LOI]: {j.get('error') or 'Khong tai duoc video nay'}")


def _execute_download_job(vu_srv, url, quality, options):
    t0 = time.time()
    use_pc = (
        (not options.get("fast_0s", False))
        and (not options.get("original_video", False))
        and (not options.get("force_ios_4k", False))
        and (quality in ("max", "2160", "1440"))
    )
    pc_url = _find_pc_gpu_server() if use_pc else None
    if pc_url:
        print(f"\n⚡ Phat hien PC GPU ({pc_url}) -> Tai 4K + Encode GPU sieu nhanh...")
        try:
            pc_job = _run_via_pc_gpu(pc_url, url, quality, options)
            if pc_job and pc_job.get("status") == "done":
                _print_result_summary(pc_job, time.time() - t0)
                return
            if pc_job and pc_job.get("error"):
                print(f"  [PC GPU bao loi: {pc_job.get('error')} -> Chuyen ve iPhone 0s an toan]")
        except Exception as exc:
            print(f"  [Mat ket noi PC GPU ({exc}) -> Chuyen ve iPhone 0s an toan]")
        # Never stall iPhone CPU for hours if PC disconnected mid-way unless user explicitly forced on-device 4K transcode
        if not options.get("force_ios_4k", False):
            options = dict(options, allow_uhd_transcode=False, fast_0s=True)

    job_id = str(uuid.uuid4())[:8]
    vu_srv.JOBS[job_id] = {
        "id": job_id,
        "url": url,
        "quality": quality,
        "options": options,
        "status": "queued",
        "progress": "0%",
        "created_at": time.time(),
    }

    print(f"\nBat dau xu ly tren iPhone [{quality.upper()} | {options['audio_mode']} | sub:{options['sub_mode']}]...")
    t0 = time.time()

    def _safe_worker():
        try:
            vu_srv.run_phone_download_worker(job_id, url, quality, options)
        except BaseException as exc:
            j_ref = vu_srv.JOBS.get(job_id)
            if isinstance(j_ref, dict) and j_ref.get("status") not in ("done", "error"):
                j_ref["status"] = "error"
                j_ref["error"] = f"{type(exc).__name__}: {exc}"

    worker = threading.Thread(target=_safe_worker, daemon=True)
    worker.start()

    last_sig = None
    last_print_t = 0.0
    while worker.is_alive():
        j = vu_srv.JOBS.get(job_id, {})
        st = j.get("status", "...")
        prog = j.get("progress", "")
        spd = j.get("speed", "") if st == "downloading" else ""
        eta = j.get("eta", "") if st == "downloading" else ""
        sig = (st, prog, spd)
        now = time.time()
        # Throttle WKWebView terminal lines on iOS to prevent scrollback RAM growth during long 4K60 encodes
        status_changed = (last_sig is None) or (sig[0] != last_sig[0])
        prog_changed = (sig != last_sig) and ((now - last_print_t) >= 1.5)
        heartbeat = (now - last_print_t) >= 10.0
        if status_changed or prog_changed or heartbeat:
            eta_sfx = f" · con {eta}" if eta else ""
            line = f"  [{now - t0:5.1f}s] {st} · {prog} {spd}{eta_sfx}".strip()
            print(line, flush=True)
            last_sig = sig
            last_print_t = now
        time.sleep(0.6)

    _print_result_summary(vu_srv.JOBS.get(job_id, {}), time.time() - t0)
    vu_srv.JOBS.clear()
    gc.collect()


def run_cli():
    eng_ver = _ensure_ytdlp()
    _cleanup_stale_temps()
    original_video = ("--original-video" in sys.argv) or ("--vlc" in sys.argv)
    vu_srv = _load_server_engine()
    pc_live = _find_pc_gpu_server()

    print("=" * 52)
    print("  VU DOWNLOADER FINAL v6.1 — iPhone a-Shell")
    print(f"  Engine: yt-dlp {eng_ver} + 12-Luong 8MB Turbo + 1-Pass 4K60")
    if pc_live:
        print(f"  PC GPU: SAN SANG ({pc_live}) -> 4K Camera Roll ~2 phut!")
    else:
        print("  PC GPU: DANG TAT (Che do iPhone doc lap)")
    print("  Song ngu & Sub VI+EN chon ngay trong Files · Gallery")
    _print_ios_storage_banner()
    print("=" * 52)

    while True:
        try:
            clip_url = _read_clipboard_url()
            if clip_url:
                print(f"\nLink trong Clipboard: {clip_url}")
                raw = input("Bam Enter de dung luon, dan link khac, hoac 'q' de thoat: ").strip()
                if raw.lower() == "q":
                    break
                url = _clean_url(raw) if raw else clip_url
            else:
                raw = input("\nDan link Video (hoac 'q' de thoat): ").strip()
                if not raw or raw.lower() == "q":
                    break
                url = _clean_url(raw)
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not url.startswith("http"):
            print("Link khong hop le, thu lai!")
            continue

        pc_live = _find_pc_gpu_server()
        default_opts = {
            "dual_audio": True,
            "audio_mode": "dual",
            "sub_mode": "embed",
            "sub_langs": "vi,en",
            "sub_format": "srt",
            "auto_subs": True,
        }

        print("\nChon che do nhanh:")
        if pc_live:
            print("  [1] Toi da 4K/60fps Camera Roll (.mp4 · PC GPU ~1-3 phut -> Tep & Anh) [Mac dinh]")
            print("  [2] 1080p FHD 0s ngay tren iPhone (.mp4 · Tep & Camera Roll)")
            print("  [3] Tuy chinh chi tiet (2K / 720p / MP3 / FLAC / Chi Sub)")
            print("  [4] Ban goc 4K VP9/AV1 0s (Mo bang VLC / Outplayer)")
        else:
            print("  [1] Chuan Tep & Camera Roll NHANH 0s (.mp4 ~1-2 phut · YT 1080p / TT-IG Max) [Mac dinh]")
            print("  [2] Dung 4K/60fps NGUYEN BAN 0s (~2 phut · Mo bang VLC/Outplayer, Anh khong doc VP9)")
            print("  [3] Tuy chinh chi tiet (720p / 480p / MP3 / FLAC / Chi Sub)")
        print("  [9] Tat PC + 4K 60fps + Gallery + Audio 128k & Sub VI+EN (12 Luong Wi-Fi + VideoToolbox) [Mac dinh]")
        mode_c = input("Nhap so (Enter = Muc 9): ").strip().lower() or "9"
        if mode_c == "w":
            run_web()
            return

        use_original_video = original_video
        fast_0s = False
        allow_uhd = False
        force_ios_4k = False
        fast_4k60_gallery = False

        if mode_c == "9":
            quality = "max"
            options = dict(default_opts)
            # Option [9]: Pure offline on iPhone, true 4K 60fps -> MP4 Gallery + embedded VI/EN dual audio & VI/EN subs + full Wi-Fi!
            use_original_video = False
            fast_0s = False
            allow_uhd = True
            force_ios_4k = True
            fast_4k60_gallery = True
            print("\n  [Muc 9] Tat PC · Full Wi-Fi · 4K 60fps -> Gallery MP4 · Audio/Sub VI+EN")
            print("  (Luu y: Giu man hinh a-Shell sang, khong tat/thoat app trong luc dong goi 4K)")
            _print_ios_storage_banner()
        elif mode_c == "3":
            quality, options = _prompt_custom_options()
            if not pc_live:
                fast_0s = True
        elif mode_c == "2":
            options = dict(default_opts)
            if pc_live:
                quality = "1080"
                fast_0s = True
            else:
                quality = "max"
                use_original_video = True
        elif mode_c == "4" and pc_live:
            quality = "max"
            options = dict(default_opts)
            use_original_video = True
        else:
            quality = "max"
            options = dict(default_opts)
            if pc_live and not use_original_video:
                allow_uhd = True
            else:
                fast_0s = True

        options["original_video"] = use_original_video
        options["fast_0s"] = fast_0s
        options["allow_uhd_transcode"] = allow_uhd
        options["force_ios_4k"] = force_ios_4k
        options["fast_4k60_gallery"] = fast_4k60_gallery
        _execute_download_job(vu_srv, url, quality, options)


def _open_safari_soon():
    time.sleep(1.0)
    try:
        subprocess.Popen(["open", "http://127.0.0.1:7788/"])
    except Exception:
        pass


def run_auto(raw_arg="", force_opt9=False):
    """1-cham tu dong (Apple Shortcut GUI 'VU YouTube 4K' / App (3)): ho tro tron goi Muc [9] & cac che do nhanh."""
    eng_ver = _ensure_ytdlp()
    _cleanup_stale_temps()
    vu_srv = _load_server_engine()

    parts = [p.strip() for p in (raw_arg or "").split("|")] if raw_arg else []
    url = _clean_url(parts[0]) if (parts and parts[0]) else _read_clipboard_url()
    if not url or not url.startswith("http"):
        print("Khong tim thay link hop le tu Shortcut / App (3) / Clipboard!")
        return

    quality = (parts[1] if len(parts) > 1 and parts[1] else "max").lower()
    audio_mode = (parts[2] if len(parts) > 2 and parts[2] else "dual").lower()
    sub_mode = (parts[3] if len(parts) > 3 and parts[3] else "embed").lower()
    sub_langs = (parts[4] if len(parts) > 4 and parts[4] else "vi,en")
    preset = (parts[5] if len(parts) > 5 and parts[5] else "").lower()

    if quality in ("mp3", "m4a", "flac", "wav"):
        sub_mode = "none"
    elif quality == "sub":
        sub_mode = "only"

    use_orig = (preset == "vlc") or ("--original-video" in sys.argv) or ("--vlc" in sys.argv)
    is_fast0s = (preset == "fast0s")
    is_opt9 = force_opt9 or (preset == "opt9") or ("--opt9" in sys.argv) or ("--force-ios-4k" in sys.argv) or (
        (not use_orig) and (not is_fast0s) and quality in ("max", "2160", "1440")
    )
    pc_live = bool(_find_pc_gpu_server()) if not is_opt9 else False
    options = {
        "dual_audio": (audio_mode == "dual"),
        "audio_mode": audio_mode,
        "sub_mode": sub_mode,
        "sub_langs": sub_langs,
        "sub_format": "srt",
        "auto_subs": True,
        "original_video": use_orig,
        "fast_0s": is_fast0s or ((not use_orig) and (not pc_live) and (not is_opt9)),
        "allow_uhd_transcode": (not use_orig) and (pc_live or is_opt9),
        "force_ios_4k": is_opt9,
        "fast_4k60_gallery": is_opt9,
    }

    mode_lbl = "MUC [9] 4K60 GALLERY" if is_opt9 else ("4K GOC VLC" if use_orig else ("NHANH 0s" if is_fast0s else quality.upper()))
    print("=" * 52)
    print(f"  VU DOWNLOADER FINAL v6.0 — {mode_lbl}")
    print(f"  Engine: yt-dlp {eng_ver} + 10 Luong 8MB Turbo")
    print(f"  Link: {url[:68]}")
    print(f"  Che do: {quality.upper()} | {audio_mode} | sub:{sub_mode} ({sub_langs})")
    _print_ios_storage_banner()
    print("  (Giu man hinh a-Shell sang de iOS khong tam dung)")
    print("=" * 52)
    _execute_download_job(vu_srv, url, quality, options)


def run_web():
    _ensure_ytdlp()
    _cleanup_stale_temps()
    force_upd = ("--update" in sys.argv)
    srv_path = _sync_pwa_bundle(force=force_upd)
    _sync_sibling_bundle(force_upd=force_upd)
    os.environ["PORT"] = "7788"
    os.environ["VU_IOS_ON_DEVICE"] = "1"
    print("=" * 52)
    print("  VU DOWNLOADER FINAL v6.0 — App GUI Web tren iPhone")
    print("  Mo Safari: http://127.0.0.1:7788/")
    print("  Luu vao:   Tep (Files) -> a-Shell -> VuDownloads")
    _print_ios_storage_banner()
    print("  [Luu y]: Video >30s hay quay lai man hinh a-Shell de iOS khong ngat!")
    print("=" * 52)
    threading.Thread(target=_open_safari_soon, daemon=True).start()
    runpy.run_path(srv_path, run_name="__main__")


if __name__ == "__main__":
    if "-h" in sys.argv or "--help" in sys.argv:
        print((__doc__ or "").strip())
    elif "--pc" in sys.argv:
        idx = sys.argv.index("--pc")
        raw_pc = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        saved = _save_pc_host(raw_pc)
        print(f"Da luu PC GPU server: {saved}" if saved else "Cach dung: python vu_ios.py --pc 192.168.11.2")
    elif "--opt9" in sys.argv:
        idx = sys.argv.index("--opt9")
        arg_val = sys.argv[idx + 1] if (idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--")) else ""
        run_auto(arg_val, force_opt9=True)
    elif "--auto" in sys.argv:
        idx = sys.argv.index("--auto")
        arg_val = sys.argv[idx + 1] if (idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--")) else ""
        run_auto(arg_val)
    elif "--update" in sys.argv and "--web" not in sys.argv:
        _sync_pwa_bundle(force=True)
        _ensure_ytdlp(force_upgrade=True)
        print("Da cap nhat phien ban moi nhat!")
    elif "--web" in sys.argv:
        run_web()
    else:
        run_cli()
