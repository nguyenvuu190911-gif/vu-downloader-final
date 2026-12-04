"""
VU DOWNLOADER FINAL v5.1 — iPhone On-Device Edition (App Store: a-Shell / a-Shell mini)
Chay 100% doc lap bang chinh mang 4G/Wi-Fi cua iPhone (iPhone 8 / iPhone 12+) — KHONG CAN BAT PC!

Mac dinh LUON tai chuan MP4 (H.264/HEVC + AAC +faststart) mo ngay trong Tep & luu thang Camera Roll:
    python vu_ios.py

Che do Web giao dien giong App (http://127.0.0.1:7788/):
    python vu_ios.py --web

Giu ban goc VP9/AV1 cho app ngoai (VLC / Outplayer — KHONG luu duoc Camera Roll):
    python vu_ios.py --vlc

Cap nhat code & yt-dlp nightly moi nhat tu Cloud:
    python vu_ios.py --update
"""
import importlib.util
import os
import re
import runpy
import subprocess
import sys
import threading
import time
import uuid

OUT_DIR = os.path.expanduser("~/Documents/VuDownloads")
PWA_DIR = os.path.expanduser("~/Documents/vu_pwa")
BASE_URL = "https://vu-downloader-final.onrender.com"
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(PWA_DIR, exist_ok=True)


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


def _load_server_engine():
    os.environ["VU_IOS_ON_DEVICE"] = "1"
    srv_path = _sync_pwa_bundle(force=("--update" in sys.argv))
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
    try:
        for fn in os.listdir(OUT_DIR):
            if fn.startswith("vu_") and fn.endswith((".part", "_ioscompat.mp4", ".mkv", ".ytdl")):
                fp = os.path.join(OUT_DIR, fn)
                if os.path.isfile(fp):
                    os.remove(fp)
    except Exception:
        pass


def run_cli():
    eng_ver = _ensure_ytdlp()
    _cleanup_stale_temps()
    original_video = ("--original-video" in sys.argv) or ("--vlc" in sys.argv)
    vu_srv = _load_server_engine()

    print("=" * 52)
    print("  VU DOWNLOADER FINAL v5.1 — iPhone a-Shell")
    print(f"  Engine: yt-dlp {eng_ver} (Chuan MP4 Tep & Kho Anh)")
    print("  Che do VLC/Outplayer (VP9/AV1)" if original_video else "  Mac dinh [1] Max chuan MP4 Phat ngay Tep & Kho Anh")
    print("  Mang 4G/Wi-Fi iPhone · Khong lo iOS treo nen")
    print("  Song ngu Viet+Anh · Da Sub · No-Overlap · 0s Remux")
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

        print("\nChon che do nhanh:")
        print("  [1] Toi da Chuan iPhone (.mp4 · Phat ngay Tep & Luu Camera Roll · 2 tieng + Sub vi,en) [Mac dinh]")
        print("  [2] 1080p FHD Nhanh & Nhe (.mp4 · Phat ngay Tep & Luu Camera Roll)")
        print("  [3] Tuy chinh chi tiet (MP3 / FLAC / Chi Sub / Chon ngon ngu)")
        print("  [4] Ban goc 4K VP9/AV1 cho VLC/Outplayer (KHONG mo duoc trong Tep/Kho Anh)")
        mode_c = input("Nhap so (mac dinh 1): ").strip() or "1"

        use_original_video = original_video

        if mode_c == "3":
            quality, options = _prompt_custom_options()
        elif mode_c == "2":
            quality = "1080"
            options = {
                "dual_audio": True,
                "audio_mode": "dual",
                "sub_mode": "embed",
                "sub_langs": "vi,en",
                "sub_format": "srt",
                "auto_subs": True,
            }
        elif mode_c == "4":
            quality = "max"
            use_original_video = True
            options = {
                "dual_audio": True,
                "audio_mode": "dual",
                "sub_mode": "embed",
                "sub_langs": "vi,en",
                "sub_format": "srt",
                "auto_subs": True,
            }
        else:
            quality = "max"
            options = {
                "dual_audio": True,
                "audio_mode": "dual",
                "sub_mode": "embed",
                "sub_langs": "vi,en",
                "sub_format": "srt",
                "auto_subs": True,
            }

        options["original_video"] = use_original_video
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

        print(f"\nBat dau xu ly [{quality.upper()} | {options['audio_mode']} | sub:{options['sub_mode']}]...")
        t0 = time.time()
        worker = threading.Thread(
            target=vu_srv.run_phone_download_worker,
            args=(job_id, url, quality, options),
            daemon=True,
        )
        worker.start()

        last_line = ""
        while worker.is_alive():
            j = vu_srv.JOBS.get(job_id, {})
            st = j.get("status", "...")
            spd = j.get("speed", "") if st == "downloading" else ""
            line = f"  [{time.time() - t0:5.1f}s] {st} · {j.get('progress', '')} {spd}".strip()
            if line != last_line:
                print(line, flush=True)
                last_line = line
            time.sleep(1.0)

        j = vu_srv.JOBS.get(job_id, {})
        dt = time.time() - t0
        if j.get("status") == "done":
            mb = round((j.get("file_size") or 0) / (1024 * 1024), 1)
            print("\n" + "=" * 52)
            result = "DA TAI BAN GOC" if j.get("photos_compatible") is False else "XONG"
            print(f"{result} TRONG {dt:.1f}s!")
            print(f"  File: {j.get('filename')} ({mb} MB)")
            if j.get("video_resolution"):
                print(f"  Chuan: {j.get('video_resolution')} | {j.get('video_codec')}/{j.get('audio_codec')}")
            if j.get("sub_filename"):
                print(f"  Sub:  {j.get('sub_filename')}")
            print("  Vi tri: Tep (Files) -> Tren iPhone -> a-Shell -> VuDownloads")
            if j.get("photos_compatible") is True:
                print("  Kho Anh: Mo Tep -> Chia se -> Luu video.")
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


def _open_safari_soon():
    time.sleep(1.0)
    try:
        subprocess.Popen(["open", "http://127.0.0.1:7788/"])
    except Exception:
        pass


def run_auto(raw_arg=""):
    """1-cham tu dong (App (3) -> Apple Shortcut 'VU 4K iPhone'): khong hoi lai, khong can cookies, 0s remux."""
    eng_ver = _ensure_ytdlp()
    _cleanup_stale_temps()
    vu_srv = _load_server_engine()

    parts = [p.strip() for p in (raw_arg or "").split("|")] if raw_arg else []
    url = _clean_url(parts[0]) if (parts and parts[0]) else _read_clipboard_url()
    if not url or not url.startswith("http"):
        print("Khong tim thay link hop le tu App (3) hoac Clipboard!")
        return

    quality = (parts[1] if len(parts) > 1 and parts[1] else "max").lower()
    audio_mode = (parts[2] if len(parts) > 2 and parts[2] else "dual").lower()
    sub_mode = (parts[3] if len(parts) > 3 and parts[3] else "embed").lower()
    sub_langs = (parts[4] if len(parts) > 4 and parts[4] else "vi,en")

    options = {
        "dual_audio": (audio_mode == "dual"),
        "audio_mode": audio_mode,
        "sub_mode": sub_mode,
        "sub_langs": sub_langs,
        "sub_format": "srt",
        "auto_subs": True,
        "original_video": ("--original-video" in sys.argv) or ("--vlc" in sys.argv),
    }

    print("=" * 52)
    print("  VU DOWNLOADER FINAL v5.1 — iPhone AUTO MP4")
    print(f"  Engine: yt-dlp {eng_ver} · Khong can PC/Cookies")
    print(f"  Link: {url[:68]}")
    print(f"  Che do: {quality.upper()} | {audio_mode} | sub:{sub_mode} ({sub_langs}) | 0s remux")
    print("=" * 52)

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
    t0 = time.time()
    worker = threading.Thread(
        target=vu_srv.run_phone_download_worker,
        args=(job_id, url, quality, options),
        daemon=True,
    )
    worker.start()

    last_line = ""
    while worker.is_alive():
        j = vu_srv.JOBS.get(job_id, {})
        st = j.get("status", "...")
        spd = j.get("speed", "") if st == "downloading" else ""
        line = f"  [{time.time() - t0:5.1f}s] {st} · {j.get('progress', '')} {spd}".strip()
        if line != last_line:
            print(line, flush=True)
            last_line = line
        time.sleep(1.0)

    j = vu_srv.JOBS.get(job_id, {})
    dt = time.time() - t0
    if j.get("status") == "done":
        mb = round((j.get("file_size") or 0) / (1024 * 1024), 1)
        dur = j.get("duration_sec") or 0
        print("\n" + "=" * 52)
        print(f"XONG TRONG {dt:.1f}s!")
        print(f"  File: {j.get('filename')} ({mb} MB)")
        if j.get("video_resolution"):
            print(f"  Chuan: {j.get('video_resolution')} | {j.get('video_codec')}/{j.get('audio_codec')}")
        if j.get("sub_filename"):
            print(f"  Sub:  {j.get('sub_filename')}")
        print("  Vi tri: Tep (Files) -> Tren iPhone -> a-Shell -> VuDownloads")
        if dur > 900:
            print(f"  Video dai ({int(dur // 60)} phut > 15 phut): Da luu ban BEST QUALITY trong Tep -> Cham Chia se -> Luu video (hoac mo bang VLC/Outplayer neu 4K VP9).")
        else:
            print("  Mo Tep -> Chia se -> Luu video ve Kho Anh (hoac mo VLC/Outplayer neu 4K VP9).")
        print("=" * 52)
    else:
        print(f"\n[LOI]: {j.get('error') or 'Khong tai duoc video nay'}")


def run_web():
    _ensure_ytdlp()
    srv_path = _sync_pwa_bundle(force=("--update" in sys.argv))
    os.environ["PORT"] = "7788"
    os.environ["VU_IOS_ON_DEVICE"] = "1"
    print("=" * 52)
    print("  VU DOWNLOADER FINAL v5.1 — Web UI tren iPhone")
    print("  Link: http://127.0.0.1:7788/")
    print("  Luu vao: Tep (Files) -> a-Shell -> VuDownloads")
    print("=" * 52)
    threading.Thread(target=_open_safari_soon, daemon=True).start()
    runpy.run_path(srv_path, run_name="__main__")


if __name__ == "__main__":
    if "-h" in sys.argv or "--help" in sys.argv:
        print((__doc__ or "").strip())
    elif "--auto" in sys.argv:
        idx = sys.argv.index("--auto")
        arg_val = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        run_auto(arg_val)
    elif "--update" in sys.argv and "--web" not in sys.argv:
        _sync_pwa_bundle(force=True)
        _ensure_ytdlp(force_upgrade=True)
        print("Da cap nhat phien ban moi nhat!")
    elif "--web" in sys.argv:
        run_web()
    else:
        run_cli()
