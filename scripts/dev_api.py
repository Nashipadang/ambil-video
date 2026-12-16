import os
import sys
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.download import handler as DownloadHandler
from api.extract import handler as ExtractHandler


class LocalRouter(DownloadHandler, ExtractHandler):
    def do_GET(self):
        if self.path.startswith("/api/download"):
            DownloadHandler.do_GET(self)
            return
        ExtractHandler.do_GET(self)

    def do_POST(self):
        if self.path.startswith("/api/extract"):
            ExtractHandler.do_POST(self)
            return
        self._send_json(404, {"error": "Endpoint tidak ditemukan."})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8001), LocalRouter)
    print("Python extractor dev server listening on http://127.0.0.1:8001")
    server.serve_forever()
