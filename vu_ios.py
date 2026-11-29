"""
VU DOWNLOADER FINAL v4.1 — iPhone 12 On-Device Edition (App Store: a-Shell / a-Shell mini)
Chay 100% doc lap bang chinh mang 4G/Wi-Fi cua iPhone 12 — KHONG CAN BAT PC!
Ho tro: Best 4K/8K, 1080p, 720p, MP3, M4A, FLAC, Phu de .srt (nhung/hardsub/roi), Dual-Audio.

Cai dat 1 lan duy nhat trong a-Shell:
    pip install -U "yt-dlp[default]"
    curl -sO https://vu-downloader-final.onrender.com/vu_ios.py

Cach dung nhanh (CLI):
    python vu_ios.py

Hoac mo giao dien App ngay tren iPhone (http://127.0.0.1:7788):
    python vu_ios.py --web
"""
import os
import re
import sys
import glob
import shutil
import subprocess

OUT_DIR = os.path.expanduser("~/Documents/VuDownloads")
os.makedirs(OUT_DIR, exist_ok=True)


def _clean_url(raw):
    m = re.search(r'(https?://[^\s]+)', (raw or "").strip())
    return m.group(1).rstrip('/?,.;:!)]}“’”"\'') if m else (raw or "").strip()


def run_cli():
    print("=" * 48)
    print("  VU DOWNLOADER FINAL v4.1 — iPhone 12 (a-Shell)")
    print("  Mang iPhone truc tiep · 4K/8K · Sub · Audio")
    print("=" * 48)
    url = _clean_url(input("\nDan link Video (YouTube/TikTok/FB/IG/Douyin): "))
    if not url:
        return

    print("\nChon che do tai:")
    print("  [1] Video TOI DA (Max 4K/8K + Phu de .srt)")
    print("  [2] Video 1080p FHD (Nhanh chuan Kho Anh)")
    print("  [3] Video 720p HD (Nhe may)")
    print("  [4] Chi Nhac MP3 (320kbps)")
    print("  [5] Chi Nhac M4A / FLAC")
    print("  [6] Chi File Phu De (.srt)")
    choice = input("Nhap so (mac dinh 1): ").strip() or "1"

    u_low = url.lower()
    out_tmpl = os.path.join(OUT_DIR, "%(title).70B.%(ext)s")
    base = [
        "yt-dlp", "--no-mtime", "--no-warnings",
        "--concurrent-fragments", "16", "--http-chunk-size", "10M",
        "--retries", "8", "-o", out_tmpl
    ]
    if any(k in u_low for k in ("tiktok.com", "instagram.com", "facebook.com", "fb.watch", "douyin.com", "iesdouyin.com")):
        base.extend(["--impersonate", "chrome"])
    if "douyin.com" in u_low or "iesdouyin.com" in u_low:
        base.extend(["--referer", "https://www.douyin.com/"])
    if "youtube.com" in u_low or "youtu.be" in u_low:
        base.extend(["--extractor-args", "youtube:player_client=android,ios"])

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
        sort_s = f"{res_key},fps,hdr:12,br,size,vcodec,acodec"
        cmd = base + [
            "-f", "bv*[format_note!*UNPLAYABLE]+ba/bv*+ba/b/best",
            "-S", sort_s,
            "--merge-output-format", "mp4/mkv",
            "--write-subs", "--sub-langs", "vi,en", "--convert-subs", "srt",
            url
        ]

    print("\nDang tai bang mang iPhone 12...")
    subprocess.run(cmd)
    print(f"\nXONG! Mo app Tep (Files) -> Tren iPhone -> a-Shell -> VuDownloads")
    print("Muon dua vao Kho Anh: Cham giu video -> Chia se -> Luu video.")


def run_web():
    pwa_dir = os.path.expanduser("~/Documents/vu_pwa")
    os.makedirs(pwa_dir, exist_ok=True)
    base_url = "https://vu-downloader-final.onrender.com"
    print("Dang dong bo giao dien VU DOWNLOADER v4.1 ve iPhone...")
    for fname in ("server.py", "index.html", "manifest.json", "sw.js"):
        subprocess.run(["curl", "-fsSL", f"{base_url}/{fname}", "-o", os.path.join(pwa_dir, fname)])
    os.makedirs(os.path.join(pwa_dir, "icons"), exist_ok=True)
    for ic in ("icon-192.png", "icon-512.png", "apple-touch-icon.png", "vu_face.png"):
        subprocess.run(["curl", "-fsSL", f"{base_url}/icons/{ic}", "-o", os.path.join(pwa_dir, "icons", ic)])
    os.environ["PORT"] = "7788"
    print("Mo Safari vao: http://127.0.0.1:7788/ (Giu a-Shell mo khi dang tai!)")
    subprocess.run([sys.executable, os.path.join(pwa_dir, "server.py")])


if __name__ == "__main__":
    if "--web" in sys.argv:
        run_web()
    else:
        run_cli()
