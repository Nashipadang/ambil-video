import os
import re
import sys
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from typing import Any

import yt_dlp

_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from api.extract import is_safe_public_url


def sanitize_filename(name: str, ext: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|\r\n]+', "", name).strip()
    clean = re.sub(r"\s+", " ", clean)
    if not clean:
        clean = "ambilvideo"
    clean = clean[:80].rstrip(". ")
    safe_ext = re.sub(r"[^a-zA-Z0-9]", "", ext).lower() or "mp4"
    return f"{clean}.{safe_ext}"


def resolve_download_target(source_url: str, format_id: str) -> tuple[bool, dict[str, Any], str]:
    ok, reason = is_safe_public_url(source_url)
    if not ok:
        return False, {}, reason

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "format": format_id if format_id and format_id != "best" else "best[ext=mp4]/best",
    }

    proxy_url = os.environ.get("YTDLP_PROXY", "").strip()
    if proxy_url:
        ydl_opts["proxy"] = proxy_url

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(source_url, download=False)
            if not info:
                return False, {}, "Stream video tidak ditemukan."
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
                return False, {}, "Tautan unduhan langsung tidak tersedia."

            safe_stream, stream_err = is_safe_public_url(str(stream_url))
            if not safe_stream:
                return False, {}, stream_err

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
        return False, {}, "Gagal menyiapkan stream unduhan dari platform sumber."


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        source_url = (params.get("url") or [""])[0].strip()
        format_id = (params.get("formatId") or ["best"])[0].strip()

        if not source_url:
            self._send_text(400, "Parameter url wajib diisi.")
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

        try:
            with urllib.request.urlopen(upstream_req, timeout=30) as upstream:
                content_type = upstream.headers.get("Content-Type") or "application/octet-stream"
                content_length = upstream.headers.get("Content-Length")

                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{filename}"; filename*=UTF-8\'\'{urllib.parse.quote(filename)}',
                )
                if content_length:
                    self.send_header("Content-Length", content_length)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                while True:
                    chunk = upstream.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except BrokenPipeError:
            return
        except Exception:
            self._send_text(502, "Koneksi ke server media terputus saat mengunduh.")

    def _send_text(self, status: int, text: str):
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
