"""Bot berita eFootball & sepak bola untuk Discord (lewat webhook).

Sekali jalan: cek semua FEEDS, kirim berita baru, catat di seen.json.
Tidak butuh library tambahan, cukup Python 3.9+.
"""
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# ---------- YANG BOLEH KAMU UBAH ----------
# Tambah/hapus sumber di sini. "channel" = "efootball" atau "bola".
FEEDS = [
    {"nama": "eFootball (Steam)", "channel": "efootball", "warna": 0x1E50FF,
     "url": "https://store.steampowered.com/feeds/news/app/1665460"},
    {"nama": "ANTARA - Internasional", "channel": "bola", "warna": 0x18A558,
     "url": "https://www.antaranews.com/rss/sepakbola-internasional.xml"},
    {"nama": "ANTARA - Liga Inggris", "channel": "bola", "warna": 0x6C2BD9,
     "url": "https://www.antaranews.com/rss/sepakbola-liga-inggris-premier.xml"},
]
MAKS_PER_FEED = 1   # berita terbaru yang dikirim per sumber tiap hari
UMUR_MAKS_HARI = 3  # berita lebih tua dari ini dilewati
# ------------------------------------------

STATE = Path(__file__).with_name("seen.json")
UA = "Mozilla/5.0 (compatible; DiscordNewsBot/1.0)"


def ambil(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(5_000_000)


def bersihkan(teks, maks):
    teks = html.unescape(re.sub(r"<[^>]+>", " ", teks or ""))
    teks = re.sub(r"\s+", " ", teks).strip()
    return teks if len(teks) <= maks else teks[: maks - 1].rstrip() + "…"


def baca_feed(xml):
    """Daftar berita, urut dari yang paling lama."""
    hasil = []
    for it in ET.fromstring(xml).iter("item"):
        link = (it.findtext("link") or "").strip()
        judul = bersihkan(it.findtext("title"), 250)
        if not judul or not link.startswith(("http://", "https://")):
            continue
        try:
            tgl = parsedate_to_datetime(it.findtext("pubDate") or "")
            if tgl.tzinfo is None:
                tgl = tgl.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            tgl = datetime.now(timezone.utc)
        enc = it.find("enclosure")
        gambar = enc.get("url", "") if enc is not None else ""
        hasil.append({"judul": judul, "link": link, "tgl": tgl, "gambar": gambar,
                      "isi": bersihkan(it.findtext("description"), 220)})
    return sorted(hasil, key=lambda b: b["tgl"])


def kirim(webhook, feed, b):
    embed = {"title": b["judul"], "url": b["link"], "description": b["isi"],
             "color": feed["warna"], "timestamp": b["tgl"].isoformat(),
             "footer": {"text": feed["nama"]}}
    if b["gambar"].startswith(("http://", "https://")):
        embed["image"] = {"url": b["gambar"]}
    data = json.dumps({"embeds": [embed], "allowed_mentions": {"parse": []}}).encode()
    for _ in range(5):
        req = urllib.request.Request(webhook, data=data, headers={
            "Content-Type": "application/json", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30):
                time.sleep(1)
                return
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(min(float(e.headers.get("Retry-After") or 5), 60))
    raise RuntimeError("Discord terus membatasi kiriman (429)")


def main():
    utama = os.environ.get("DISCORD_WEBHOOK", "").strip()
    if not utama:
        sys.exit("DISCORD_WEBHOOK belum diisi.")
    # Opsional: channel terpisah khusus eFootball.
    webhook = {"bola": utama,
               "efootball": os.environ.get("DISCORD_WEBHOOK_EFOOTBALL", "").strip() or utama}

    state = json.loads(STATE.read_text()) if STATE.exists() else {"feeds": [], "seen": []}
    # Jadwal punya beberapa jam cadangan; kalau hari ini sudah jalan, lewati.
    terjadwal = os.environ.get("GITHUB_EVENT_NAME") == "schedule"
    hari_ini = datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    if terjadwal and state.get("terakhir") == hari_ini:
        print("Hari ini sudah jalan, dilewati.")
        return
    seen = dict.fromkeys(state["seen"])
    batas = datetime.now(timezone.utc) - timedelta(days=UMUR_MAKS_HARI)
    gagal = 0

    def simpan():
        state["seen"] = list(seen)[-2000:]
        STATE.write_text(json.dumps(state, indent=1))

    for feed in FEEDS:
        try:
            baru = [b for b in baca_feed(ambil(feed["url"])) if b["link"] not in seen]
            if feed["url"] not in state["feeds"]:
                # Pertama kali: kirim 1 berita terbaru saja biar channel tidak banjir.
                antre = baru[-1:]
                seen.update(dict.fromkeys(b["link"] for b in baru[:-1]))
            else:
                # Ambil yang paling baru; sisanya dianggap lewat, tidak dikirim besok.
                antre = [b for b in baru if b["tgl"] >= batas][-MAKS_PER_FEED:]
                pilih = {b["link"] for b in antre}
                seen.update(dict.fromkeys(b["link"] for b in baru if b["link"] not in pilih))
            for b in antre:
                kirim(webhook[feed["channel"]], feed, b)
                seen[b["link"]] = None
                simpan()
            if feed["url"] not in state["feeds"]:
                state["feeds"].append(feed["url"])
            simpan()
            print(f"{feed['nama']}: {len(antre)} terkirim")
        except Exception as e:  # satu sumber rusak tidak menghentikan yang lain
            gagal += 1
            print(f"::warning::{feed['nama']} gagal: {type(e).__name__}: {e}")
    if gagal == len(FEEDS):
        sys.exit("Semua sumber gagal. Cek webhook dan koneksi.")
    if terjadwal:
        state["terakhir"] = hari_ini
        simpan()


if __name__ == "__main__":
    main()
