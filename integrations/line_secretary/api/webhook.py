"""Vercel の Python 関数。LINE の Webhook URL はこの関数（/api/webhook）を指す。"""

import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _secretary import Config, handle_webhook  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        status, message = handle_webhook(
            body, self.headers.get("X-Line-Signature"), Config()
        )
        self._send(status, message)

    def do_GET(self):
        # ブラウザで開いたときの動作確認用
        self._send(200, "LINE secretary webhook is running")

    def _send(self, status: int, message: str):
        data = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
