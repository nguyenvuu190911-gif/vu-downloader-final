"""
VU DOWNLOADER FINAL v4.2 — iPhone 12 On-Device Edition (App Store: a-Shell / a-Shell mini)
Chay 100% doc lap bang chinh mang 4G/Wi-Fi cua iPhone 12 — KHONG CAN BAT PC!
Ho tro: 4K/1080p, 2 tieng (Tieng Viet + Anh goc khong phat de), da phu de (.srt vi+en), MP3/M4A/FLAC.

Khoi dong nhanh Web UI tren iPhone (http://127.0.0.1:7788/):
    python vu_ios.py --web

Cap nhat giao dien moi nhat tu Cloud:
    python vu_ios.py --web --update
"""
import importlib.util
import os
import re
import runpy
import shutil
import subprocess
import sys
import threading
import time

OUT_DIR = os.path.expanduser("~/Documents/VuDownloads")
PWA_DIR = os.path.expanduser("~/Documents/vu_pwa")
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(PWA_DIR, exist_ok=True)


def _clean_url(raw):
    m = re.search(r'(https?://[^\s]+)', (raw or "").strip())
    return m.group(1).rstrip('/?,.;:!)]}“’”"\'') if m else (raw or "").strip()


def _ensure_ytdlp():
    if importlib.util.find_spec("yt_dlp") is not None:
        return
    print("Lan dau chay: dang tu dong cai yt-dlp[default] cho iPhone...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"], check=False)


def _ytdlp_cmd():
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    return [shutil.which("yt-dlp") or "yt-dlp"]


def _has_curl_cffi():
    return importlib.util.find_spec("curl_cffi") is not None


def run_cli():
    _ensure_ytdlp()
    print("=" * 48)
    print("  VU DOWNLOADER FINAL v4.2 — iPhone 12 (a-Shell)")
    print("  Mang iPhone truc tiep · 4K/1080p · Sub · Dub")
    print("=" * 48)
    url = _clean_url(input("\nDan link Video (YouTube/TikTok/FB/IG/Douyin): "))
    if not url:
        return

    print("\nChon che do tai:")
    print("  [1] Video TOI DA + 2 tieng (Viet + Goc) + Sub vi,en")
    print("  [2] Video 1080p FHD + 2 tieng + Sub (Nhanh chuan Kho Anh)")
    print("  [3] Video 720p HD (Nhe may)")
    print("  [4] Chi Nhac MP3 (320kbps)")
    print("  [5] Chi Nhac M4A / FLAC")
    print("  [6] Chi File Phu De (.srt vi,en)")
    choice = input("Nhap so (mac dinh 1): ").strip() or "1"

    u_low = url.lower()
    out_tmpl = os.path.join(OUT_DIR, "%(title).70B.%(ext)s")
    base = [
        *_ytdlp_cmd(), "--no-mtime", "--no-warnings",
        "--concurrent-fragments", "16", "--http-chunk-size", "10M",
        "--retries", "8", "-o", out_tmpl
    ]
    ck_file = os.path.join(PWA_DIR, "temp", "yt_cookies.txt")
    if os.path.isfile(ck_file) and os.path.getsize(ck_file) > 20:
        base.extend(["--cookies", ck_file])
    if any(k in u_low for k in ("tiktok.com", "instagram.com", "facebook.com", "fb.watch", "douyin.com", "iesdouyin.com")) and _has_curl_cffi():
        base.extend(["--impersonate", "chrome"])
    if "douyin.com" in u_low or "iesdouyin.com" in u_low:
        base.extend(["--referer", "https://www.douyin.com/"])
    is_yt = ("youtube.com" in u_low or "youtu.be" in u_low)
    if is_yt:
        base.extend(["--extractor-args", "youtube:player_client=android_vr,ios,default"])

    if choice == "4":
        cmd = base + ["-x", "--audio-format", "mp3", "--audio-quality", "0", "-f", "ba/b", url]
    elif choice == "5":
        afmt = input("Chon flac hoac m4a (mac dinh m4a): ").strip().lower() or "m4a"
        cmd = base + ["-x", "--audio-format", afmt, "--audio-quality", "0", "-f", "ba/b", url]
    elif choice == "6":
        langs = input("Ngon ngu sub (vd: vi,en hoac all, mac dinh vi,en): ").strip() or "vi,en"
        cmd = base + [
            "--skip-download", "--ignore-no-formats-error", "--ignore-errors",
            "--write-subs", "--write-auto-subs", "--sub-langs", f"{langs},.*-orig",
            "--convert-subs", "srt", url
        ]
    else:
        cap = "1080" if choice == "2" else ("720" if choice == "3" else "")
        res_key = f"res:{cap}" if cap else "res"
        sort_s = f"{res_key},fps,hdr:12,vcodec:h264,aext:m4a,proto,br,size" if is_yt else f"{res_key},fps,hdr:12,br,size,vcodec,acodec"
        fmt = "bv*+ba[language^=vi]/bv*+ba/b/best" if is_yt else "bv*+ba/b/best"
        cmd = base + [
            "-f", fmt, "-S", sort_s,
            "--merge-output-format", "mp4/mkv",
            "--write-subs", "--write-auto-subs", "--sub-langs", "vi,en", "--convert-subs", "srt",
            url
        ]

    print("\nDang tai bang mang iPhone 12...")
    subprocess.run(cmd)
    print("\nXONG! Mo app Tep (Files) -> Tren iPhone -> a-Shell -> VuDownloads")
    print("Muon dua vao Kho Anh: Cham giu video -> Chia se -> Luu video.")


def _open_safari_soon():
    time.sleep(1.0)
    try:
        subprocess.Popen(["open", "http://127.0.0.1:7788/"])
    except Exception:
        pass


def run_web():
    _ensure_ytdlp()
    base_url = "https://vu-downloader-final.onrender.com"
    force_update = "--update" in sys.argv
    srv_path = os.path.join(PWA_DIR, "server.py")
    idx_path = os.path.join(PWA_DIR, "index.html")
    need_sync = force_update or (not os.path.isfile(srv_path)) or (not os.path.isfile(idx_path))

    if need_sync:
        print("Dang dong bo giao dien VU DOWNLOADER v4.2 ve iPhone...")
        for fname in ("server.py", "index.html", "manifest.json", "sw.js"):
            subprocess.run(["curl", "-fsSL", f"{base_url}/{fname}", "-o", os.path.join(PWA_DIR, fname)], check=False)
        os.makedirs(os.path.join(PWA_DIR, "icons"), exist_ok=True)
        for ic in ("icon-192.png", "icon-512.png", "apple-touch-icon.png", "vu_face.png"):
            subprocess.run(["curl", "-fsSL", f"{base_url}/icons/{ic}", "-o", os.path.join(PWA_DIR, "icons", ic)], check=False)

    os.environ["PORT"] = "7788"
    os.environ["VU_IOS_ON_DEVICE"] = "1"
    print("=" * 50)
    print("  VU DOWNLOADER FINAL — iPhone 12 (Mang 4G/Wi-Fi)")
    print("  Link giao dien: http://127.0.0.1:7788/")
    print("  Luu thang vao: Tep (Files) -> a-Shell -> VuDownloads")
    print("  (Giu app a-Shell mo khi dang tai!)")
    print("=" * 50)
    threading.Thread(target=_open_safari_soon, daemon=True).start()
    runpy.run_path(srv_path, run_name="__main__")


if __name__ == "__main__":
    if "--web" in sys.argv:
        run_web()
    else:
        run_cli()
