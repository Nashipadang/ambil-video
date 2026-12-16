import ipaddress
import json
import os
import socket
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from typing import Any

import yt_dlp


def detect_platform(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if any(d in host for d in ("youtube.com", "youtu.be", "youtube-nocookie.com")):
        return "YouTube"
    if any(d in host for d in ("instagram.com", "instagr.am")):
        return "Instagram"
    if any(d in host for d in ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com")):
        return "TikTok"
    if any(d in host for d in ("x.com", "twitter.com")):
        return "X"
    if any(d in host for d in ("facebook.com", "fb.watch")):
        return "Facebook"
    return "Web"


def is_safe_public_url(raw_url: str) -> tuple[bool, str]:
    try:
        parsed = urllib.parse.urlparse(raw_url.strip())
    except Exception:
        return False, "Format tautan tidak valid."

    if parsed.scheme not in ("http", "https"):
        return False, "Tautan harus diawali http:// atau https://."

    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
        return False, "Host tautan tidak diizinkan."

    if host.endswith(".local") or host.endswith(".internal"):
        return False, "Host internal tidak diizinkan."

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False, "Alamat IP privat tidak diizinkan."
    except ValueError:
        try:
            resolved = socket.getaddrinfo(host, None)[0][4][0]
            ip = ipaddress.ip_address(resolved)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False, "Domain mengarah ke IP privat yang tidak diizinkan."
        except Exception:
            pass

    return True, ""


def format_duration(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return ""
    total = int(seconds)
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def pick_formats(info: dict[str, Any]) -> list[dict[str, Any]]:
    raw_formats = info.get("formats") or []
    progressive: list[dict[str, Any]] = []
    audio_only: list[dict[str, Any]] = []
    seen_video_keys: set[tuple[int, str]] = set()
    seen_audio_keys: set[str] = set()

    for fmt in raw_formats:
        fmt_id = fmt.get("format_id")
        ext = (fmt.get("ext") or "").lower()
        url = fmt.get("url")
        if not fmt_id or not url or not str(url).startswith(("http://", "https://")):
            continue
        if ext in ("mhtml", "none") or fmt.get("protocol") in ("m3u8", "m3u8_native", "http_dash_segments"):
            continue

        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        filesize = fmt.get("filesize") or fmt.get("filesize_approx") or 0
        height = int(fmt.get("height") or 0)
        abr = int(fmt.get("abr") or fmt.get("tbr") or 0)

        if vcodec != "none" and acodec != "none" and ext in ("mp4", "webm", "mov"):
            key = (height, ext)
            if key in seen_video_keys:
                continue
            seen_video_keys.add(key)
            label = f"Video {height}p ({ext.upper()})" if height > 0 else f"Video ({ext.upper()})"
            progressive.append({
                "formatId": str(fmt_id),
                "label": label,
                "ext": ext,
                "type": "video",
                "height": height,
                "filesize": int(filesize) if filesize else None,
            })
        elif vcodec == "none" and acodec != "none" and ext in ("m4a", "mp3", "webm", "ogg", "opus"):
            if ext in seen_audio_keys:
                continue
            seen_audio_keys.add(ext)
            bitrate_text = f" {abr} kbps" if abr > 0 else ""
            audio_only.append({
                "formatId": str(fmt_id),
                "label": f"Audio {ext.upper()}{bitrate_text}",
                "ext": ext,
                "type": "audio",
                "height": 0,
                "abr": abr,
                "filesize": int(filesize) if filesize else None,
            })

    progressive.sort(key=lambda item: (item["height"], item["ext"] == "mp4"), reverse=True)
    audio_only.sort(key=lambda item: (item.get("abr") or 0, item["ext"] == "m4a"), reverse=True)

    combined = progressive[:4] + audio_only[:2]

    if not combined and info.get("url"):
        ext = (info.get("ext") or "mp4").lower()
        combined.append({
            "formatId": str(info.get("format_id") or "best"),
            "label": f"Video ({ext.upper()})",
            "ext": ext,
            "type": "video",
            "height": int(info.get("height") or 0),
            "filesize": info.get("filesize") or info.get("filesize_approx"),
        })

    return [
        {
            "formatId": item["formatId"],
            "label": item["label"],
            "ext": item["ext"],
            "type": item["type"],
            "filesize": item.get("filesize"),
        }
        for item in combined
    ]


def extract_via_remote(url: str, endpoint: str) -> dict[str, Any]:
    req = urllib.request.Request(
        endpoint,
        data=json.dumps({"url": url}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def map_ytdlp_error(msg: str, platform: str) -> str:
    lower = msg.lower()
    if "private" in lower or "login required" in lower or "sign in" in lower or "cookies" in lower:
        return f"Konten {platform} bersifat privat atau meminta login/verifikasi bot dari server."
    if "unavailable" in lower or "removed" in lower or "not found" in lower or "404" in lower:
        return "Video tidak ditemukan atau sudah dihapus oleh pemiliknya."
    if "429" in lower or "rate limit" in lower or "too many requests" in lower:
        return f"Server sedang dibatasi oleh {platform}. Coba lagi beberapa saat."
    if "unsupported url" in lower:
        return "Tautan ini belum didukung. Pastikan memakai link postingan video publik."
    return f"Gagal mengambil info video dari {platform}. Periksa tautan lalu coba lagi."


def extract_video_metadata(url: str) -> tuple[int, dict[str, Any]]:
    ok, reason = is_safe_public_url(url)
    if not ok:
        return 400, {"error": reason}

    platform = detect_platform(url)

    remote_endpoint = os.environ.get("EXTRACTOR_API_URL", "").strip()
    if remote_endpoint:
        try:
            remote_data = extract_via_remote(url, remote_endpoint)
            return 200, remote_data
        except Exception:
            pass

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "socket_timeout": 20,
        "nocheckcertificate": False,
    }

    proxy_url = os.environ.get("YTDLP_PROXY", "").strip()
    if proxy_url:
        ydl_opts["proxy"] = proxy_url

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return 422, {"error": f"Tidak ada data video yang ditemukan di {platform}."}
            if "entries" in info and info["entries"]:
                info = next((e for e in info["entries"] if e), None) or info

            formats = pick_formats(info)
            if not formats:
                return 422, {
                    "error": f"Format unduhan langsung tidak tersedia untuk video {platform} ini."
                }

            return 200, {
                "title": info.get("title") or f"Video {platform}",
                "author": info.get("uploader") or info.get("channel") or info.get("creator") or "",
                "duration": format_duration(info.get("duration")),
                "thumbnail": info.get("thumbnail") or "",
                "platform": platform,
                "sourceUrl": info.get("webpage_url") or url,
                "formats": formats,
            }
    except yt_dlp.utils.DownloadError as err:
        return 422, {"error": map_ytdlp_error(str(err), platform)}
    except Exception:
        return 500, {"error": "Terjadi kesalahan saat memproses tautan. Coba lagi nanti."}


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16384:
                self._send_json(400, {"error": "Permintaan tidak valid."})
                return
            body = self.rfile.read(length)
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Body JSON tidak valid."})
            return

        url = str(payload.get("url") or "").strip()
        if not url:
            self._send_json(400, {"error": "Tempelkan tautan video terlebih dahulu."})
            return

        status, result = extract_video_metadata(url)
        self._send_json(status, result)

    def do_GET(self):
        self._send_json(405, {"error": "Gunakan metode POST untuk mengekstrak metadata."})

    def _send_json(self, status: int, data: dict[str, Any]):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)
