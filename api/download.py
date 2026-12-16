import json
import os
import re
import shutil
import sys
import tempfile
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
    get_ffmpeg_exe,
    get_node_exe,
    is_safe_public_url,
)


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
        req = urllib.request.Request(
            endpoint,
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        data = payload.get("data") or {}
        stream_url = data.get(key) or data.get("play") or ""
        if not stream_url or not str(stream_url).startswith(("http://", "https://")):
            return False, {}, "Stream TikTok tidak tersedia."
        ok, err = is_safe_public_url(str(stream_url))
        if not ok:
            return False, {}, err
        ext = "mp3" if key == "music" else "mp4"
        return (
            True,
            {
                "streamUrl": str(stream_url),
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
            r'"contentUrl"\s*:\s*("(?:[^"\\]|\\.)*")',
        ):
            m = re.search(pattern, html)
            if m:
                candidate = json.loads(m.group(1)).replace("\\/", "/")
                ok, err = is_safe_public_url(candidate)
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


def build_ytdlp_attempts(platform: str) -> list[dict[str, Any]]:
    base: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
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


def resolve_download_target(source_url: str, format_id: str) -> tuple[bool, dict[str, Any], str]:
    ok, reason = is_safe_public_url(source_url)
    if not ok:
        return False, {}, reason

    if format_id.startswith("tikwm:"):
        return resolve_tikwm_stream(source_url, format_id.split(":", 1)[1])

    if format_id == "ig:embed":
        return resolve_ig_embed_stream(source_url)

    platform = detect_platform(source_url)
    for base_opts in build_ytdlp_attempts(platform):
        ydl_opts = dict(base_opts)
        ydl_opts["skip_download"] = True
        ydl_opts["format"] = format_id if format_id and format_id != "best" else "best[ext=mp4]/best"

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(source_url, download=False)
                if not info:
                    continue
                if "entries" in info and info["entries"]:
                    info = next((e for e in info["entries"] if e), None) or info

                stream_url = info.get("url")
                headers = info.get("http_headers") or {}
                ext = info.get("ext") or "mp4"
                title = info.get("title") or "ambilvideo"

                if not stream_url:
                    for fmt in info.get("formats") or []:
                        if str(fmt.get("format_id")) == str(format_id) and fmt.get("url"):
                            stream_url = fmt.get("url")
                            headers = fmt.get("http_headers") or headers
                            ext = fmt.get("ext") or ext
                            break

                if not stream_url or not str(stream_url).startswith(("http://", "https://")):
                    continue

                safe_stream, _ = is_safe_public_url(str(stream_url))
                if not safe_stream:
                    continue

                return (
                    True,
                    {
                        "streamUrl": str(stream_url),
                        "headers": headers,
                        "ext": str(ext),
                        "title": str(title),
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

        if not source_url:
            self._send_text(400, "Parameter url wajib diisi.")
            return

        ok, reason = is_safe_public_url(source_url)
        if not ok:
            self._send_text(400, reason)
            return

        platform = detect_platform(source_url)
        if not format_id.startswith(("tikwm:", "ig:")) and (mode == "mux" or platform == "YouTube"):
            self._handle_ytdlp_download(source_url, format_id, mux=(mode == "mux"))
            return

        ok, target, err = resolve_download_target(source_url, format_id)
        if not ok:
            self._send_text(422, err)
            return

        req_headers = {
            str(k): str(v)
            for k, v in (target.get("headers") or {}).items()
            if str(k).lower() not in ("host", "content-length")
        }
        if "User-Agent" not in req_headers:
            req_headers["User-Agent"] = "Mozilla/5.0"

        upstream_req = urllib.request.Request(target["streamUrl"], headers=req_headers, method="GET")
        filename = sanitize_filename(target["title"], target["ext"])

        headers_sent = False
        try:
            with urllib.request.urlopen(upstream_req, timeout=30) as upstream:
                content_type = upstream.headers.get("Content-Type") or "application/octet-stream"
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
        except BrokenPipeError:
            return
        except Exception:
            if headers_sent:
                return
            if not format_id.startswith(("tikwm:", "ig:")):
                self._handle_ytdlp_download(source_url, format_id, mux=False)
                return
            self._send_text(502, "Koneksi ke server media terputus saat mengunduh.")

    def _handle_ytdlp_download(self, source_url: str, format_id: str, mux: bool):
        ffmpeg_exe = get_ffmpeg_exe()
        if mux and not ffmpeg_exe:
            self._send_text(500, "FFmpeg tidak tersedia untuk menggabungkan video dan audio.")
            return

        platform = detect_platform(source_url)
        tmp_dir = tempfile.mkdtemp(prefix="ambilvideo_")
        try:
            out_template = os.path.join(tmp_dir, "output.%(ext)s")
            title = "ambilvideo"
            downloaded = False

            for base_opts in build_ytdlp_attempts(platform):
                ydl_opts = dict(base_opts)
                ydl_opts["outtmpl"] = out_template
                if mux:
                    ydl_opts["ffmpeg_location"] = ffmpeg_exe
                    ydl_opts["format"] = f"{format_id}+bestaudio[ext=m4a]/{format_id}+bestaudio/best"
                    ydl_opts["merge_output_format"] = "mp4"
                else:
                    ydl_opts["format"] = format_id if format_id and format_id != "best" else "best[ext=mp4]/best"

                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(source_url, download=True)
                        if "entries" in info and info["entries"]:
                            info = next((e for e in info["entries"] if e), None) or info
                        title = (info or {}).get("title") or title
                        downloaded = True
                        break
                except Exception:
                    for leftover in os.listdir(tmp_dir):
                        try:
                            os.remove(os.path.join(tmp_dir, leftover))
                        except Exception:
                            pass
                    continue

            if not downloaded and not mux and platform == "YouTube" and ffmpeg_exe:
                fallback_opts = dict(build_ytdlp_attempts(platform)[0])
                fallback_opts.update({
                    "outtmpl": out_template,
                    "ffmpeg_location": ffmpeg_exe,
                    "format": "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio",
                    "merge_output_format": "mp4",
                })
                try:
                    with yt_dlp.YoutubeDL(fallback_opts) as ydl:
                        info = ydl.extract_info(source_url, download=True)
                        if "entries" in info and info["entries"]:
                            info = next((e for e in info["entries"] if e), None) or info
                        title = (info or {}).get("title") or title
                        downloaded = True
                except Exception:
                    pass

            if not downloaded:
                self._send_text(422, "Gagal mengunduh media dari platform sumber.")
                return

            files = [
                os.path.join(tmp_dir, f)
                for f in os.listdir(tmp_dir)
                if os.path.isfile(os.path.join(tmp_dir, f))
            ]
            if not files:
                self._send_text(500, "Berkas unduhan tidak ditemukan.")
                return

            output_file = max(files, key=os.path.getsize)
            ext = os.path.splitext(output_file)[1].lstrip(".") or "mp4"
            filename = sanitize_filename(title, ext)
            file_size = os.path.getsize(output_file)

            mime_map = {
                "mp4": "video/mp4",
                "webm": "video/webm",
                "m4a": "audio/mp4",
                "mp3": "audio/mpeg",
            }
            content_type = mime_map.get(ext.lower(), "application/octet-stream")

            headers_sent = False
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Disposition", build_content_disposition(filename))
            self.send_header("Content-Length", str(file_size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            headers_sent = True

            with open(output_file, "rb") as fp:
                while True:
                    chunk = fp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except BrokenPipeError:
            return
        except Exception:
            if not headers_sent:
                self._send_text(422, "Gagal menyiapkan berkas unduhan.")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _send_text(self, status: int, text: str):
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
