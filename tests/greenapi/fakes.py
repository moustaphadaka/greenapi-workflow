"""In-process fakes for observer tests: a scriptable HTTP upstream."""

from __future__ import annotations

import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Callable, Iterable, Mapping

Reply = tuple[int, Mapping[str, str], "bytes | Iterable[bytes]"]
Handler = Callable[[str, str, Mapping[str, str], bytes], Reply]


class FakeUpstream:
    """HTTP/1.1 server whose replies come from a function.

    A reply body given as an iterable of byte strings is streamed with chunked
    transfer encoding, one chunk per item (used for event streams).
    """

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[dict[str, object]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "FakeUpstream":
        upstream = self

        class RequestHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _any(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                headers = {k.lower(): v for k, v in self.headers.items()}
                upstream.requests.append(
                    {"method": self.command, "path": self.path, "headers": headers, "body": body}
                )
                status, reply_headers, reply_body = upstream.handler(self.command, self.path, headers, body)
                self.send_response_only(status)
                for name, value in reply_headers.items():
                    self.send_header(name, value)
                if isinstance(reply_body, (bytes, bytearray)):
                    if status not in (204, 304):
                        self.send_header("Content-Length", str(len(reply_body)))
                    self.end_headers()
                    if self.command != "HEAD" and status not in (204, 304):
                        self.wfile.write(reply_body)
                    return
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                try:
                    for piece in reply_body:
                        if piece == b"__sleep__":
                            time.sleep(0.05)
                            continue
                        self.wfile.write(f"{len(piece):X}\r\n".encode() + piece + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                except OSError:
                    self.close_connection = True

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _any

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler)
        self._server.daemon_threads = True
        self._thread = Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._server = None
