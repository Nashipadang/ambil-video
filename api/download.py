import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from typing import Any

import yt_dlp

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from api.extract import (
    detect_platform,
    extract_youtube_id,
    fetch_invidious_video,
    get_ffmpeg_exe,
    get_node_exe,
    is_safe_public_url,
)


def is_allowed_googlevideo_url(raw_url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(raw_url.strip())
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if not re.match(r"^[a-z0-9-]+\.googlevideo\.com$", host):
        return False
    if parsed.path != "/videoplayback":
        return False
    return True


def sanitize_filename(name: str, ext: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|\r\n]+', "", name).strip()
    clean = re.sub(r"\s+", " ", clean)
    if not clean:
        clean = "ambilvideo"
    clean = clean[:80].rstrip(". ")
    safe_ext = re.sub(r"[^a-zA-Z0-9]", "", ext).lower() or "mp4"
    return f"{clean}.{safe_ext}"


def build_content_disposition(filename: str) -> str:
    ascii_only = re.sub(r"[^\x20-\x7E]", "", filename).replace('"', "'").strip()
    if not ascii_only or ascii_only.startswith("."):
        ext = os.path.splitext(filename)[1] or ".mp4"
        ascii_only = f"ambilvideo{ext}"
    return f'attachment; filename="{ascii_only}"; filename*=UTF-8\'\'{urllib.parse.quote(filename)}'


def resolve_tikwm_stream(source_url: str, key: str) -> tuple[bool, dict[str, Any], str]:
    try:
        endpoint = "https://www.tikwm.com/api/?" + urllib.parse.urlencode({"url": source_url, "hd": 1})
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
        data = payload.get("data") or {}
        if key == "music":
            raw_stream = data.get("music") or ""
        else:
            raw_stream = data.get(key) or data.get("play") or data.get("hdplay") or ""
        stream_url = str(raw_stream).strip()
        if stream_url.startswith("/"):
            stream_url = urllib.parse.urljoin("https://www.tikwm.com", stream_url)
        if not stream_url or not stream_url.startswith(("http://", "https://")):
            return False, {}, "Stream TikTok tidak tersedia."
        ok, err = is_safe_public_url(stream_url)
        if not ok:
            return False, {}, err
        ext = "mp3" if key == "music" else "mp4"
        return (
            True,
            {
                "streamUrl": stream_url,
                "headers": {"User-Agent": "Mozilla/5.0", "Referer": "https://www.tikwm.com/"},
                "ext": ext,
                "title": data.get("title") or "tiktok-video",
            },
            "",
        )
    except Exception:
        return False, {}, "Gagal mengambil stream unduhan TikTok."


def resolve_ig_embed_stream(source_url: str) -> tuple[bool, dict[str, Any], str]:
    try:
        clean = source_url.split("?")[0].rstrip("/")
        match = re.search(r"/(reel|reels|p|tv)/([^/?#]+)", clean)
        if not match:
            return False, {}, "Tautan Instagram tidak valid."
        kind, shortcode = match.group(1), match.group(2)
        segment = "reel" if kind in ("reel", "reels") else "p"
        embed_url = f"https://www.instagram.com/{segment}/{shortcode}/embed/captioned/"
        req = urllib.request.Request(
            embed_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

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
                ok, _ = is_safe_public_url(candidate)
                if ok:
                    return (
                        True,
                        {
                            "streamUrl": candidate,
                            "headers": {"User-Agent": "Mozilla/5.0"},
                            "ext": "mp4",
                            "title": f"instagram-{shortcode}",
                        },
                        "",
                    )
        return False, {}, "Stream Instagram tidak ditemukan."
    except Exception:
        return False, {}, "Gagal mengambil stream Instagram."


def resolve_invidious_targets(
    source_url: str, itag: str, mux: bool
) -> tuple[bool, dict[str, Any], str]:
    video_id = extract_youtube_id(source_url)
    if not video_id:
        return False, {}, "ID video YouTube tidak valid."
    fetched = fetch_invidious_video(video_id)
    if not fetched:
        return False, {}, "Gagal menghubungi server fallback YouTube."
    base_url, data = fetched
    title = str(data.get("title") or "youtube-video")

    adaptive = data.get("adaptiveFormats") or []
    streams = data.get("formatStreams") or []

    selected = next(
        (f for f in adaptive + streams if str(f.get("itag")) == itag and f.get("url")),
        None,
    )
    if not selected:
        return False, {}, "Format video yang dipilih tidak tersedia lagi."

    stream_url = str(selected.get("url") or "")
    container = str(selected.get("container") or "mp4").lower()
    mime = str(selected.get("type") or "").lower()
    is_audio = mime.startswith("audio/")
    if is_audio and container == "mp4":
        container = "m4a"

    if not mux or is_audio or selected in streams:
        return (
            True,
            {
                "mode": "direct",
                "streamUrl": stream_url,
                "fallbackUrl": f"{base_url}/latest_version?id={video_id}&itag={itag}&local=true",
                "headers": {"User-Agent": "Mozilla/5.0"},
                "ext": container,
                "title": title,
            },
            "",
        )

    best_audio = next(
        (
            f
            for f in adaptive
            if str(f.get("type") or "").lower().startswith("audio/")
            and str(f.get("container") or "").lower() in ("m4a", "mp4")
            and f.get("url")
        ),
        None,
    ) or next(
        (
            f
            for f in adaptive
            if str(f.get("type") or "").lower().startswith("audio/") and f.get("url")
        ),
        None,
    )
    if not best_audio:
        return False, {}, "Track audio tidak tersedia untuk video ini."

    audio_itag = str(best_audio.get("itag") or "140")
    return (
        True,
        {
            "mode": "mux",
            "videoUrl": stream_url,
            "audioUrl": str(best_audio.get("url")),
            "fallbackVideoUrl": f"{base_url}/latest_version?id={video_id}&itag={itag}&local=true",
            "fallbackAudioUrl": f"{base_url}/latest_version?id={video_id}&itag={audio_itag}&local=true",
            "userAgent": "Mozilla/5.0",
            "ext": "mp4",
            "title": title,
        },
        "",
    )


def build_ytdlp_attempts(platform: str) -> list[dict[str, Any]]:
    base: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 25,
    }
    node_exe = get_node_exe()
    if node_exe:
        base["js_runtimes"] = {"node": {"path": node_exe}}
    proxy_url = os.environ.get("YTDLP_PROXY", "").strip()
    if proxy_url:
        base["proxy"] = proxy_url

    attempts = [base]
    if platform == "YouTube":
        fallback = dict(base)
        fallback["extractor_args"] = {"youtube": {"player_client": ["android_vr", "tv", "web"]}}
        attempts.append(fallback)
    return attempts


def resolve_ytdlp_targets(
    source_url: str, format_id: str, mux: bool, kind: str = ""
) -> tuple[bool, dict[str, Any], str]:
    platform = detect_platform(source_url)
    is_audio = kind == "audio" or format_id == "audio"
    for base_opts in build_ytdlp_attempts(platform):
        ydl_opts = dict(base_opts)
        if mux:
            ydl_opts["format"] = f"{format_id}+bestaudio[ext=m4a]/{format_id}+bestaudio/best[ext=mp4]/best"
        elif is_audio:
            ydl_opts["format"] = f"{format_id}/bestaudio/best" if format_id and format_id != "best" else "bestaudio/best"
        elif format_id and format_id != "best":
            ydl_opts["format"] = f"{format_id}/best[ext=mp4]/best"
        else:
            ydl_opts["format"] = "best[ext=mp4]/best"

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(source_url, download=False)
                if not info:
                    continue
                if "entries" in info and info["entries"]:
                    info = next((e for e in info["entries"] if e), None) or info

                cookiejar = ydl.cookiejar
                title = str(info.get("title") or "ambilvideo")
                requested = info.get("requested_formats") or []
                if mux and len(requested) >= 2:
                    v_fmt, a_fmt = requested[0], requested[1]
                    v_url = str(v_fmt.get("url") or "")
                    a_url = str(a_fmt.get("url") or "")
                    if v_url.startswith(("http://", "https://")) and a_url.startswith(("http://", "https://")):
                        ua = str((v_fmt.get("http_headers") or {}).get("User-Agent") or "Mozilla/5.0")
                        return (
                            True,
                            {
                                "mode": "mux",
                                "videoUrl": v_url,
                                "audioUrl": a_url,
                                "userAgent": ua,
                                "ext": "mp4",
                                "title": title,
                                "cookiejar": cookiejar,
                            },
                            "",
                        )

                stream_url = str(info.get("url") or "")
                headers = info.get("http_headers") or {}
                ext = str(info.get("ext") or ("m4a" if is_audio else "mp4"))
                if not stream_url:
                    for fmt in info.get("formats") or []:
                        if str(fmt.get("format_id")) == str(format_id) and fmt.get("url"):
                            stream_url = str(fmt.get("url"))
                            headers = fmt.get("http_headers") or headers
                            ext = str(fmt.get("ext") or ext)
                            break

                if stream_url.startswith(("http://", "https://")):
                    safe_stream, _ = is_safe_public_url(stream_url)
                    if safe_stream:
                        return (
                            True,
                            {
                                "mode": "direct",
                                "streamUrl": stream_url,
                                "headers": headers,
                                "ext": ext,
                                "title": title,
                                "cookiejar": cookiejar,
                            },
                            "",
                        )
        except Exception:
            continue

    return False, {}, "Gagal menyiapkan stream unduhan dari platform sumber."


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        source_url = (params.get("url") or [""])[0].strip()
        format_id = (params.get("formatId") or ["best"])[0].strip()
        mode = (params.get("mode") or ["direct"])[0].strip()

        if format_id == "extmux":
            v_url = (params.get("vUrl") or [""])[0].strip()
            a_url = (params.get("aUrl") or [""])[0].strip()
            title = (params.get("title") or ["ambilvideo"])[0].strip()
            if not is_allowed_googlevideo_url(v_url) or not is_allowed_googlevideo_url(a_url):
                self._send_text(400, "Stream media eksternal tidak diizinkan.")
                return
            if not self._stream_pipe_mux({
                "videoUrl": v_url,
                "audioUrl": a_url,
                "userAgent": "Mozilla/5.0",
                "title": title,
            }):
                self._send_text(422, "Gagal menggabungkan stream video dan audio.")
            return

        if format_id == "extdirect":
            v_url = (params.get("vUrl") or [""])[0].strip()
            title = (params.get("title") or ["ambilvideo"])[0].strip()
            ext = (params.get("ext") or ["mp4"])[0].strip()
            if not is_allowed_googlevideo_url(v_url):
                self._send_text(400, "Stream media eksternal tidak diizinkan.")
                return
            self._stream_direct({
                "streamUrl": v_url,
                "headers": {"User-Agent": "Mozilla/5.0"},
                "ext": ext,
                "title": title,
            })
            return

        if not source_url:
            self._send_text(400, "Parameter url wajib diisi.")
            return

        ok, reason = is_safe_public_url(source_url)
        if not ok:
            self._send_text(400, reason)
            return

        mux_requested = mode == "mux"
        media_kind = (params.get("type") or [""])[0].strip().lower()
        platform = detect_platform(source_url)

        if format_id.startswith("tikwm:"):
            ok, target, err = resolve_tikwm_stream(source_url, format_id.split(":", 1)[1])
            if not ok:
                self._send_text(422, err)
                return
            if not self._stream_direct(target):
                self._send_text(502, "Koneksi ke server media terputus saat mengunduh.")
            return

        if format_id == "ig:embed":
            ok, target, err = resolve_ig_embed_stream(source_url)
            if not ok:
                self._send_text(422, err)
                return
            if not self._stream_direct(target):
                self._send_text(502, "Koneksi ke server media terputus saat mengunduh.")
            return

        if format_id.startswith("inv:"):
            itag = re.sub(r"[^0-9]", "", format_id.split(":", 1)[1])
            ok, target, err = resolve_invidious_targets(source_url, itag, mux_requested)
            if not ok:
                self._send_text(422, err)
                return
            if target.get("mode") == "mux":
                if not self._stream_pipe_mux(target):
                    self._send_text(422, "Gagal menggabungkan video dan audio.")
            else:
                if not self._stream_direct(target):
                    self._send_text(502, "Koneksi ke server media terputus saat mengunduh.")
            return

        ok, target, err = resolve_ytdlp_targets(source_url, format_id, mux_requested, kind=media_kind)
        if not ok and platform == "YouTube":
            clean_itag = re.sub(r"[^0-9]", "", format_id)
            if clean_itag:
                ok, target, err = resolve_invidious_targets(source_url, clean_itag, mux_requested)

        if not ok:
            if platform == "TikTok":
                tikwm_key = "music" if (media_kind == "audio" or format_id == "audio") else "hdplay"
                ok_tk, target_tk, err_tk = resolve_tikwm_stream(source_url, tikwm_key)
                if ok_tk and self._stream_direct(target_tk):
                    return
                err = err_tk or err
            self._send_text(422, err)
            return

        if target.get("mode") == "mux":
            if self._stream_pipe_mux(target):
                return
            if platform == "YouTube":
                clean_itag = re.sub(r"[^0-9]", "", format_id)
                if clean_itag:
                    ok2, inv_target, _ = resolve_invidious_targets(source_url, clean_itag, True)
                    if ok2 and self._stream_pipe_mux(inv_target):
                        return
            self._send_text(422, "Gagal menggabungkan video dan audio dari platform sumber.")
            return

        if self._stream_direct(target):
            return

        if platform == "TikTok":
            tikwm_key = "music" if (media_kind == "audio" or format_id == "audio") else "hdplay"
            ok_tk, target_tk, _ = resolve_tikwm_stream(source_url, tikwm_key)
            if ok_tk and self._stream_direct(target_tk):
                return

        self._send_text(502, "Koneksi ke server media terputus saat mengunduh.")

    def _stream_direct(self, target: dict[str, Any]) -> bool:
        urls_to_try = [target["streamUrl"]]
        if target.get("fallbackUrl"):
            urls_to_try.append(target["fallbackUrl"])

        req_headers = {
            str(k): str(v)
            for k, v in (target.get("headers") or {}).items()
            if str(k).lower() not in ("host", "content-length")
        }
        if "User-Agent" not in req_headers:
            req_headers["User-Agent"] = "Mozilla/5.0"

        cookiejar = target.get("cookiejar")
        opener = (
            urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookiejar))
            if cookiejar is not None
            else urllib.request.build_opener()
        )

        filename = sanitize_filename(target["title"], target["ext"])
        headers_sent = False

        for candidate_url in urls_to_try:
            safe_u, _ = is_safe_public_url(candidate_url)
            if not safe_u:
                continue
            upstream_req = urllib.request.Request(candidate_url, headers=req_headers, method="GET")
            try:
                with opener.open(upstream_req, timeout=30) as upstream:
                    content_type = upstream.headers.get("Content-Type") or "application/octet-stream"
                    if content_type.lower().startswith("text/html"):
                        continue
                    content_length = upstream.headers.get("Content-Length")

                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Disposition", build_content_disposition(filename))
                    if content_length:
                        self.send_header("Content-Length", content_length)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    headers_sent = True

                    while True:
                        chunk = upstream.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                return True
            except BrokenPipeError:
                return True
            except Exception:
                if headers_sent:
                    return True
                continue

        return False

    def _stream_pipe_mux(self, target: dict[str, Any]) -> bool:
        ffmpeg_exe = get_ffmpeg_exe()
        if not ffmpeg_exe:
            return False

        pairs = [(target["videoUrl"], target["audioUrl"])]
        if target.get("fallbackVideoUrl") and target.get("fallbackAudioUrl"):
            pairs.append((target["fallbackVideoUrl"], target["fallbackAudioUrl"]))

        ua = str(target.get("userAgent") or "Mozilla/5.0")
        filename = sanitize_filename(target["title"], "mp4")

        for v_url, a_url in pairs:
            safe_v, _ = is_safe_public_url(v_url)
            safe_a, _ = is_safe_public_url(a_url)
            if not safe_v or not safe_a:
                continue

            cmd = [
                ffmpeg_exe,
                "-loglevel",
                "error",
                "-user_agent",
                ua,
                "-i",
                v_url,
                "-user_agent",
                ua,
                "-i",
                a_url,
                "-c:v",
                "copy",
                "-c:a",
                "copy",
                "-f",
                "mp4",
                "-movflags",
                "frag_keyframe+empty_moov",
                "pipe:1",
            ]

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            headers_sent = False
            try:
                assert proc.stdout is not None
                first_chunk = proc.stdout.read(65536)
                if not first_chunk:
                    proc.wait(timeout=5)
                    continue

                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Disposition", build_content_disposition(filename))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                headers_sent = True

                self.wfile.write(first_chunk)
                self.wfile.flush()

                while True:
                    chunk = proc.stdout.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()

                proc.wait(timeout=5)
                return True
            except BrokenPipeError:
                proc.kill()
                return True
            except Exception:
                proc.kill()
                if headers_sent:
                    return True
                continue
            finally:
                if proc.poll() is None:
                    proc.kill()

        return False

    def _send_text(self, status: int, text: str):
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
