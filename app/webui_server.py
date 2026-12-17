"""Tiny localhost HTTP server for the WebView2 front-end pages."""
from __future__ import annotations

import threading
import mimetypes
import secrets
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class _Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/asset/"):
            token = self.path[len("/asset/"):].split("?", 1)[0]
            try:
                with self.server.assets_lock:
                    path = self.server.assets.get(token)
            except Exception:
                path = None
            if path is None or not path.is_file():
                self.send_error(404)
                return
            try:
                payload = path.read_bytes()
            except OSError:
                self.send_error(404)
                return
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            try:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except OSError:
                pass
            return
        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass


class _WebUIServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.assets: dict = {}
        self.assets_lock = threading.Lock()


class WebUIServer:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self._httpd: _WebUIServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            raise RuntimeError("WebUIServer not started")
        return int(self._httpd.server_address[1])

    def start(self) -> int:
        if self._httpd is not None:
            return self.port
        handler = partial(_Handler, directory=str(self.directory))
        self._httpd = _WebUIServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        daemon=True, name="webui-http")
        self._thread.start()
        return self.port

    def url(self, page: str) -> str:
        if self._httpd is None:
            self.start()
        return f"http://127.0.0.1:{self.port}/{page.lstrip('/')}"

    def asset_url(self, path: Path | str) -> str:
        """Expose one local image to the WebView through an unguessable URL."""
        self.start()
        file_path = Path(path)
        if not file_path.is_file() or self._httpd is None:
            return ""
        token = secrets.token_urlsafe(16)
        with self._httpd.assets_lock:
            self._httpd.assets[token] = file_path.resolve()
        return f"http://127.0.0.1:{self.port}/asset/{token}"

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
            except Exception:
                pass
            self._httpd = None
