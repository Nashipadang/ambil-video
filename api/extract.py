import ipaddress
import json
import os
import re
import shutil
import socket
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from typing import Any

import yt_dlp

DEFAULT_INVIDIOUS_INSTANCES = [
    "https://yt.chocolatemoo53.com",
]


def get_node_exe() -> str | None:
    try:
        import nodejs_wheel

        root_dir = os.path.dirname(nodejs_wheel.__file__)
        bin_dir = root_dir if os.name == "nt" else os.path.join(root_dir, "bin")
        candidate = os.path.join(bin_dir, "node.exe" if os.name == "nt" else "node")
        if os.path.isfile(candidate):
            return candidate
    except Exception:
        pass
    return shutil.which("node")


def get_ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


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


def extract_youtube_id(url: str) -> str | None:
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if "youtu.be" in host:
        vid = path.strip("/").split("/")[0]
        return vid if re.match(r"^[A-Za-z0-9_-]{11}$", vid) else None
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        qs = urllib.parse.parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            vid = qs["v"][0]
            return vid if re.match(r"^[A-Za-z0-9_-]{11}$", vid) else None
        m = re.match(r"^/(?:shorts|embed|live|v)/([A-Za-z0-9_-]{11})", path)
        if m:
            return m.group(1)
    return None


def get_invidious_instances() -> list[str]:
    instances = list(DEFAULT_INVIDIOUS_INSTANCES)
    try:
        req = urllib.request.Request(
            "https://api.invidious.io/instances.json?sort_by=health",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for entry in data[:12]:
            if (
                isinstance(entry, list)
                and len(entry) >= 2
                and isinstance(entry[1], dict)
                and entry[1].get("api")
            ):
                uri = str(entry[1].get("uri") or "").rstrip("/")
                if uri.startswith("https://") and uri not in instances:
                    instances.append(uri)
    except Exception:
        pass
    return instances[:6]


def fetch_invidious_video(video_id: str) -> tuple[str, dict[str, Any]] | None:
    for base in get_invidious_instances():
        try:
            req = urllib.request.Request(
                f"{base}/api/v1/videos/{video_id}",
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and (
                data.get("adaptiveFormats") or data.get("formatStreams")
            ):
                return base, data
            print(f"[invidious] {base} empty formats: {list(data.keys()) if isinstance(data, dict) else type(data)}", file=sys.stderr)
        except Exception as err:
            print(f"[invidious] {base} failed: {err}", file=sys.stderr)
            continue
    return None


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


def compute_resolution(fmt: dict[str, Any]) -> int:
    width = int(fmt.get("width") or 0)
    height = int(fmt.get("height") or 0)
    if width > 0 and height > 0:
        return min(width, height)
    return height or width


def codec_priority(vcodec: str) -> int:
    vc = (vcodec or "").lower()
    if vc.startswith("avc1") or "h264" in vc:
        return 3
    if vc.startswith("vp9") or vc.startswith("vp09"):
        return 2
    if vc.startswith("av01"):
        return 1
    return 0


def mark_primary_format(formats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    videos = [f for f in formats if f["type"] == "video"]
    audios = [f for f in formats if f["type"] == "audio"]

    videos.sort(key=lambda item: (item.get("resolution") or 0), reverse=True)
    audios.sort(key=lambda item: (item.get("abr") or 0, item["ext"] == "m4a"), reverse=True)

    primary_idx = -1
    for idx, item in enumerate(videos):
        if item.get("resolution") == 1080:
            primary_idx = idx
            break
    if primary_idx == -1 and videos:
        primary_idx = 0

    for idx, item in enumerate(videos):
        item["isPrimary"] = idx == primary_idx
    for item in audios:
        item["isPrimary"] = False

    ordered = videos + audios
    return [
        {
            "formatId": item["formatId"],
            "label": item["label"],
            "ext": item["ext"],
            "type": item["type"],
            "resolution": item.get("resolution"),
            "filesize": item.get("filesize"),
            "needsMux": bool(item.get("needsMux")),
            "isPrimary": bool(item.get("isPrimary")),
        }
        for item in ordered
    ]


def pick_formats(info: dict[str, Any]) -> list[dict[str, Any]]:
    raw_formats = info.get("formats") or []
    can_mux = get_ffmpeg_exe() is not None

    best_audio_size = 0
    audio_candidates: list[dict[str, Any]] = []
    video_by_resolution: dict[int, dict[str, Any]] = {}

    for fmt in raw_formats:
        fmt_id = fmt.get("format_id")
        ext = (fmt.get("ext") or "").lower()
        url = fmt.get("url")
        protocol = fmt.get("protocol") or ""
        if not fmt_id or not url or not str(url).startswith(("http://", "https://")):
            continue
        if ext in ("mhtml", "none") or protocol in ("m3u8", "m3u8_native", "http_dash_segments"):
            continue

        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        filesize = int(fmt.get("filesize") or fmt.get("filesize_approx") or 0)
        abr = int(fmt.get("abr") or fmt.get("tbr") or 0)

        if vcodec == "none" and acodec != "none" and ext in ("m4a", "mp3", "webm", "ogg", "opus"):
            if ext == "m4a" and filesize > best_audio_size:
                best_audio_size = filesize
            audio_candidates.append({
                "formatId": str(fmt_id),
                "label": f"Audio {ext.upper()} {abr} kbps" if abr > 0 else f"Audio {ext.upper()}",
                "ext": ext,
                "type": "audio",
                "resolution": 0,
                "abr": abr,
                "filesize": filesize or None,
                "needsMux": False,
            })
            continue

        if vcodec != "none" and ext in ("mp4", "webm", "mov"):
            has_audio = acodec != "none"
            if not has_audio and not can_mux:
                continue

            res = compute_resolution(fmt)
            if res <= 0:
                continue

            score = (
                (20 if (not has_audio and can_mux) else (10 if has_audio else 0))
                + (50 if ext == "mp4" else 0)
                + codec_priority(vcodec) * 10
                + (1 if filesize > 0 else 0)
            )
            existing = video_by_resolution.get(res)
            if existing and existing["_score"] >= score:
                continue

            est_size = filesize
            if not has_audio and est_size > 0 and best_audio_size > 0:
                est_size += best_audio_size

            display_ext = "MP4" if not has_audio or ext == "mp4" else ext.upper()
            video_by_resolution[res] = {
                "_score": score,
                "formatId": str(fmt_id),
                "label": f"Video {res}p ({display_ext})",
                "ext": "mp4" if not has_audio else ext,
                "type": "video",
                "resolution": res,
                "filesize": est_size or None,
                "needsMux": not has_audio,
            }

    dedup_audio: dict[str, dict[str, Any]] = {}
    for a in sorted(audio_candidates, key=lambda x: x["abr"], reverse=True):
        if a["ext"] not in dedup_audio:
            dedup_audio[a["ext"]] = a

    videos = list(video_by_resolution.values())
    audios = list(dedup_audio.values())[:2]

    if not videos and info.get("url"):
        ext = (info.get("ext") or "mp4").lower()
        res = compute_resolution(info)
        videos.append({
            "formatId": str(info.get("format_id") or "best"),
            "label": f"Video {res}p ({ext.upper()})" if res > 0 else f"Video ({ext.upper()})",
            "ext": ext,
            "type": "video",
            "resolution": res,
            "filesize": info.get("filesize") or info.get("filesize_approx"),
            "needsMux": False,
        })

    return mark_primary_format(videos + audios)


def extract_youtube_invidious(url: str) -> dict[str, Any] | None:
    video_id = extract_youtube_id(url)
    if not video_id:
        return None
    fetched = fetch_invidious_video(video_id)
    if not fetched:
        return None
    _, data = fetched

    can_mux = get_ffmpeg_exe() is not None
    video_by_res: dict[int, dict[str, Any]] = {}
    audio_candidates: list[dict[str, Any]] = []
    best_audio_size = 0

    for fmt in data.get("adaptiveFormats") or []:
        itag = str(fmt.get("itag") or "")
        mime = str(fmt.get("type") or "").lower()
        container = str(fmt.get("container") or "").lower()
        stream_url = str(fmt.get("url") or "")
        if not itag or not stream_url.startswith(("http://", "https://")):
            continue

        try:
            clen = int(fmt.get("clen") or 0)
        except Exception:
            clen = 0

        if mime.startswith("audio/") and container in ("m4a", "webm", "mp4"):
            ext = "m4a" if container in ("m4a", "mp4") else "webm"
            try:
                abr = int(int(fmt.get("bitrate") or 0) / 1000)
            except Exception:
                abr = 0
            if ext == "m4a" and clen > best_audio_size:
                best_audio_size = clen
            audio_candidates.append({
                "formatId": f"inv:{itag}",
                "label": f"Audio {ext.upper()} {abr} kbps" if abr > 0 else f"Audio {ext.upper()}",
                "ext": ext,
                "type": "audio",
                "resolution": 0,
                "abr": abr,
                "filesize": clen or None,
                "needsMux": False,
            })
            continue

        if mime.startswith("video/") and container in ("mp4", "webm") and can_mux:
            q_label = str(fmt.get("qualityLabel") or "")
            m_res = re.search(r"(\d{3,4})p", q_label)
            res = int(m_res.group(1)) if m_res else 0
            if res <= 0 and fmt.get("size"):
                parts = str(fmt["size"]).split("x")
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    res = min(int(parts[0]), int(parts[1]))
            if res <= 0:
                continue

            score = (
                (50 if container == "mp4" else 0)
                + codec_priority(mime.split("codecs=")[-1].strip('"')) * 10
                + (1 if clen > 0 else 0)
            )
            existing = video_by_res.get(res)
            if existing and existing["_score"] >= score:
                continue

            est_size = (clen + best_audio_size) if (clen > 0 and best_audio_size > 0) else clen
            video_by_res[res] = {
                "_score": score,
                "formatId": f"inv:{itag}",
                "label": f"Video {res}p (MP4)",
                "ext": "mp4",
                "type": "video",
                "resolution": res,
                "filesize": est_size or None,
                "needsMux": True,
            }

    for fmt in data.get("formatStreams") or []:
        itag = str(fmt.get("itag") or "")
        container = str(fmt.get("container") or "mp4").lower()
        stream_url = str(fmt.get("url") or "")
        if not itag or not stream_url.startswith(("http://", "https://")):
            continue
        q_label = str(fmt.get("qualityLabel") or "")
        m_res = re.search(r"(\d{3,4})p", q_label)
        res = int(m_res.group(1)) if m_res else 360
        if res not in video_by_res:
            video_by_res[res] = {
                "_score": 10,
                "formatId": f"inv:{itag}",
                "label": f"Video {res}p ({container.upper()})",
                "ext": container,
                "type": "video",
                "resolution": res,
                "filesize": None,
                "needsMux": False,
            }

    dedup_audio: dict[str, dict[str, Any]] = {}
    for a in sorted(audio_candidates, key=lambda x: x["abr"], reverse=True):
        if a["ext"] not in dedup_audio:
            dedup_audio[a["ext"]] = a

    formats = mark_primary_format(list(video_by_res.values()) + list(dedup_audio.values())[:2])
    if not formats:
        return None

    thumbs = data.get("videoThumbnails") or []
    thumb = ""
    for t in thumbs:
        if t.get("quality") in ("maxresdefault", "sddefault", "high"):
            thumb = str(t.get("url") or "")
            break
    if not thumb and thumbs:
        thumb = str(thumbs[0].get("url") or "")
    if not thumb:
        thumb = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"

    return {
        "title": data.get("title") or "Video YouTube",
        "author": data.get("author") or "",
        "duration": format_duration(data.get("lengthSeconds")),
        "thumbnail": thumb,
        "platform": "YouTube",
        "sourceUrl": f"https://www.youtube.com/watch?v={video_id}",
        "formats": formats,
    }


def extract_tiktok_tikwm(url: str) -> dict[str, Any] | None:
    try:
        endpoint = "https://www.tikwm.com/api/?" + urllib.parse.urlencode({"url": url, "hd": 1})
        payload: dict[str, Any] = {}
        for attempt in range(2):
            req = urllib.request.Request(
                endpoint,
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if payload.get("code") == -1 and attempt == 0:
                time.sleep(1.1)
                continue
            break
        if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
            return None
        data = payload["data"]
        formats: list[dict[str, Any]] = []
        if data.get("hdplay"):
            formats.append({
                "formatId": "tikwm:hdplay",
                "label": "Video 1080p HD (MP4)",
                "ext": "mp4",
                "type": "video",
                "resolution": 1080,
                "filesize": data.get("hd_size") or None,
                "needsMux": False,
            })
        if data.get("play"):
            formats.append({
                "formatId": "tikwm:play",
                "label": "Video 720p (MP4)",
                "ext": "mp4",
                "type": "video",
                "resolution": 720,
                "filesize": data.get("size") or None,
                "needsMux": False,
            })
        if data.get("wmplay"):
            formats.append({
                "formatId": "tikwm:wmplay",
                "label": "Video Watermark (MP4)",
                "ext": "mp4",
                "type": "video",
                "resolution": 540,
                "filesize": data.get("wm_size") or None,
                "needsMux": False,
            })
        if data.get("music"):
            formats.append({
                "formatId": "tikwm:music",
                "label": "Audio MP3",
                "ext": "mp3",
                "type": "audio",
                "resolution": 0,
                "abr": 128,
                "filesize": None,
                "needsMux": False,
            })
        if not formats:
            return None

        author_obj = data.get("author") or {}
        author_name = author_obj.get("nickname") or author_obj.get("unique_id") or ""
        cover_url = str(data.get("cover") or data.get("origin_cover") or "")
        if cover_url.startswith("/"):
            cover_url = urllib.parse.urljoin("https://www.tikwm.com", cover_url)
        return {
            "title": (data.get("title") or "Video TikTok").strip(),
            "author": author_name,
            "duration": format_duration(data.get("duration")),
            "thumbnail": cover_url,
            "platform": "TikTok",
            "sourceUrl": url,
            "formats": mark_primary_format(formats),
        }
    except Exception:
        return None


def extract_instagram_embed(url: str) -> dict[str, Any] | None:
    try:
        clean = url.split("?")[0].rstrip("/")
        match = re.search(r"/(reel|reels|p|tv)/([^/?#]+)", clean)
        if not match:
            return None
        kind, shortcode = match.group(1), match.group(2)
        segment = "reel" if kind in ("reel", "reels") else "p"
        embed_url = f"https://www.instagram.com/{segment}/{shortcode}/embed/captioned/"
        req = urllib.request.Request(
            embed_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        video_url = None
        for pattern in (
            r'"video_url"\s*:\s*("(?:[^"\\]|\\.)*")',
            r'"playable_url"\s*:\s*("(?:[^"\\]|\\.)*")',
            r'"contentUrl"\s*:\s*("(?:[^"\\]|\\.)*")',
            r'<meta\s+property="og:video"\s+content="([^"]+)"',
        ):
            m = re.search(pattern, html)
            if m:
                raw_val = m.group(1)
                candidate = (
                    json.loads(raw_val) if raw_val.startswith('"') else raw_val
                ).replace("\\/", "/").replace("&amp;", "&")
                if candidate.startswith(("http://", "https://")):
                    video_url = candidate
                    break

        if not video_url:
            return None

        thumb_url = ""
        m_thumb = re.search(r'"thumbnailUrl"\s*:\s*("(?:[^"\\]|\\.)*")', html)
        if m_thumb:
            thumb_url = json.loads(m_thumb.group(1)).replace("\\/", "/")

        author = ""
        m_author = re.search(r'"owner"\s*:\s*\{[^}]*"username"\s*:\s*"([^"]+)"', html)
        if m_author:
            author = m_author.group(1)

        title = f"Instagram {segment.upper()} {shortcode}"
        m_cap = re.search(r'class="CaptionUsername"[^>]*>.*?</a>(.*?)</div>', html, re.S)
        if m_cap:
            stripped = re.sub(r"<[^>]+>", " ", m_cap.group(1))
            stripped = re.sub(r"\s+", " ", stripped).strip()
            if stripped:
                title = stripped[:120]

        formats = mark_primary_format([
            {
                "formatId": "ig:embed",
                "label": "Video Asli (MP4)",
                "ext": "mp4",
                "type": "video",
                "resolution": 1080,
                "filesize": None,
                "needsMux": False,
            }
        ])
        return {
            "title": title,
            "author": author,
            "duration": "",
            "thumbnail": thumb_url,
            "platform": "Instagram",
            "sourceUrl": url,
            "formats": formats,
        }
    except Exception:
        return None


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
    if (
        "not available to everyone" in lower
        or "certain audiences" in lower
        or "age" in lower
        or "restricted" in lower
    ):
        return (
            f"Konten {platform} ini dibatasi untuk usia/audiens tertentu atau membutuhkan login. "
            "Hanya konten publik terbuka yang dapat diunduh tanpa akun."
        )
    if "private" in lower or "login required" in lower or "sign in" in lower or "cookies" in lower:
        return f"Konten {platform} bersifat privat atau meminta verifikasi login/bot dari server."
    if "unavailable" in lower or "removed" in lower or "not found" in lower or "404" in lower:
        return "Video tidak ditemukan atau sudah dihapus oleh pemiliknya."
    if "429" in lower or "rate limit" in lower or "too many requests" in lower:
        return f"Server sedang dibatasi oleh {platform}. Coba lagi beberapa saat."
    if "unsupported url" in lower:
        return "Tautan ini belum didukung. Pastikan memakai link postingan video publik."
    return f"Gagal mengambil info video dari {platform}. Periksa tautan lalu coba lagi."


def run_ytdlp_extract(url: str, platform: str) -> tuple[dict[str, Any] | None, str]:
    base_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "socket_timeout": 20,
    }
    node_exe = get_node_exe()
    if node_exe:
        base_opts["js_runtimes"] = {"node": {"path": node_exe}}

    proxy_url = os.environ.get("YTDLP_PROXY", "").strip()
    if proxy_url:
        base_opts["proxy"] = proxy_url

    attempts: list[dict[str, Any]] = [base_opts]
    if platform == "YouTube":
        for client_list in (
            ["web_embedded", "tv_simply"],
            ["android_vr", "tv", "web"],
        ):
            fallback_opts = dict(base_opts)
            fallback_opts["extractor_args"] = {
                "youtube": {"player_client": client_list}
            }
            attempts.append(fallback_opts)

    last_err = ""
    for opts in attempts:
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    continue
                if "entries" in info and info["entries"]:
                    info = next((e for e in info["entries"] if e), None) or info
                formats = pick_formats(info)
                has_video = any(f["type"] == "video" for f in formats)
                if formats and (has_video or opts is attempts[-1]):
                    return {
                        "title": info.get("title") or f"Video {platform}",
                        "author": info.get("uploader") or info.get("channel") or info.get("creator") or "",
                        "duration": format_duration(info.get("duration")),
                        "thumbnail": info.get("thumbnail") or "",
                        "platform": platform,
                        "sourceUrl": info.get("webpage_url") or url,
                        "formats": formats,
                    }, ""
        except yt_dlp.utils.DownloadError as err:
            last_err = str(err)
        except Exception as err:
            last_err = str(err)

    return None, last_err


def extract_video_metadata(url: str) -> tuple[int, dict[str, Any]]:
    ok, reason = is_safe_public_url(url)
    if not ok:
        return 400, {"error": reason}

    platform = detect_platform(url)

    remote_endpoint = os.environ.get("EXTRACTOR_API_URL", "").strip()
    if remote_endpoint:
        try:
            return 200, extract_via_remote(url, remote_endpoint)
        except Exception:
            pass

    data, last_err = run_ytdlp_extract(url, platform)
    if data and data.get("formats"):
        has_video = any(f["type"] == "video" for f in data["formats"])
        if has_video or platform != "YouTube":
            return 200, data

    if platform == "YouTube":
        inv_data = extract_youtube_invidious(url)
        if inv_data:
            return 200, inv_data
        if data and data.get("formats"):
            return 200, data

    if platform == "TikTok":
        tikwm_data = extract_tiktok_tikwm(url)
        if tikwm_data:
            return 200, tikwm_data

    if platform == "Instagram":
        ig_data = extract_instagram_embed(url)
        if ig_data:
            return 200, ig_data

    if last_err:
        return 422, {"error": map_ytdlp_error(last_err, platform)}
    return 422, {"error": f"Format unduhan tidak tersedia untuk video {platform} ini."}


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
