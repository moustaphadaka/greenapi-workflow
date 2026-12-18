"""The recording proxy (P04-T02).

One loopback HTTP server per route: the ingress route sits between the
journey client and the target, and each egress route between the target and
one dependency (its Microcks mock or, in ``real`` mode, its allow-listed URL).
Bodies are forwarded byte for byte; responses without a length (event
streams) are relayed as they arrive. Entries are kept only while a recording
session is open, so the endpoints stage never pollutes journey recordings.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

from greenapi.har import EntryBuilder, Exchange, write_har
from greenapi.ports import is_address_in_use, port_in_use_error
from greenapi.safety import (
    KeyedHasher,
    PathTemplater,
    SafetyError,
    SafetyPolicy,
    ValueDictionary,
    host_of,
    is_write,
    warn_if_exposed,
)

HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
REQUEST_DROPPED = HOP_BY_HOP | {"host", "expect", "content-length"}
CHUNK = 64 * 1024


@dataclass
class Route:
    name: str
    direction: str
    service: str
    upstream: str
    mode: str
    builder: EntryBuilder
    server: ThreadingHTTPServer | None = None
    thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self.server.server_address[1]) if self.server else 0

    @property
    def url(self) -> str:
        if self.server is None:
            return ""
        host = self.server.server_address[0]
        host = "127.0.0.1" if host in ("0.0.0.0", "") else host
        return f"http://{host}:{self.port}"


@dataclass
class RecordingSession:
    name: str
    path: Path | None
    journey: str | None
    opened: float
    entries: list[dict[str, Any]] = field(default_factory=list)
    in_flight: int = 0
    closed: bool = False
    late: int = 0
    closed_at: float | None = None


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64


class RecordingProxy:
    """Forwarding proxy with one server per route and session-scoped HAR output."""

    def __init__(
        self,
        *,
        policy: SafetyPolicy,
        hasher: KeyedHasher | None = None,
        dictionary: ValueDictionary | None = None,
        timeout_s: float = 120.0,
        clock: Callable[[], float] = time.time,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.policy = policy
        self.hasher = hasher or KeyedHasher()
        self.dictionary = dictionary
        self.timeout_s = timeout_s
        self.clock = clock
        self.log = log or (lambda message: print(message, file=sys.stderr))
        self.routes: dict[str, Route] = {}
        self.refusals: list[dict[str, Any]] = []
        self.failures: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._session: RecordingSession | None = None
        self._seq = 0
        warn_if_exposed(policy.bind, "the recording proxy")

    # -- routes -------------------------------------------------------------
    def add_route(
        self,
        name: str,
        upstream: str,
        *,
        direction: str,
        service: str | None = None,
        mode: str = "real",
        port: int = 0,
        templates: list[str] | None = None,
        operations: Mapping[tuple[str, str], str] | None = None,
        port_key: str | None = None,
    ) -> Route:
        if name in self.routes:
            raise ValueError(f"Route {name!r} already exists")
        self._check_upstream(name, upstream, direction, mode)
        builder = EntryBuilder(
            self.hasher,
            self.policy,
            templater=PathTemplater(tuple(templates or ())),
            operations=operations,
            dictionary=self.dictionary,
        )
        route = Route(name, direction, service or name, upstream.rstrip("/"), mode, builder)
        handler = self._handler_for(route)
        try:
            route.server = _Server((self.policy.bind, port), handler)
        except OSError as error:
            if is_address_in_use(error):
                raise port_in_use_error(port, f"the recorder route {name}", port_key) from error
            raise
        route.thread = threading.Thread(
            target=route.server.serve_forever, kwargs={"poll_interval": 0.05}, name=f"greenapi-recorder-{name}", daemon=True
        )
        route.thread.start()
        self.routes[name] = route
        return route

    def set_upstream(self, name: str, upstream: str, *, mode: str | None = None) -> None:
        route = self.routes[name]
        new_mode = mode or route.mode
        self._check_upstream(name, upstream, route.direction, new_mode)
        route.upstream = upstream.rstrip("/")
        route.mode = new_mode

    def _check_upstream(self, name: str, upstream: str, direction: str, mode: str) -> None:
        parts = urlsplit(upstream)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SafetyError(f"Route {name}: upstream {upstream!r} is not an http(s) URL.")
        if self.policy.is_trusted(upstream):
            return
        if direction == "ingress" or mode == "real":
            self.policy.check_url(upstream, "GET", purpose=f"route {name} to {upstream}")

    def stop(self) -> None:
        for route in reversed(list(self.routes.values())):
            if route.server is not None:
                route.server.shutdown()
                route.server.server_close()
            if route.thread is not None:
                route.thread.join(timeout=5)
            route.server = None
        self.routes.clear()

    def __enter__(self) -> "RecordingProxy":
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # -- sessions -----------------------------------------------------------
    @property
    def session(self) -> RecordingSession | None:
        return self._session

    def open_session(self, name: str, *, path: Path | str | None = None, journey: str | None = None) -> RecordingSession:
        with self._lock:
            if self._session is not None:
                raise RuntimeError(f"Recording session {self._session.name!r} is still open")
            self._session = RecordingSession(name, Path(path) if path else None, journey, self.clock())
            return self._session

    def close_session(self, *, wait_s: float = 5.0) -> RecordingSession:
        with self._idle:
            session = self._session
            if session is None:
                raise RuntimeError("No recording session is open")
            deadline = time.monotonic() + wait_s
            while session.in_flight and time.monotonic() < deadline:
                self._idle.wait(timeout=max(deadline - time.monotonic(), 0.01))
            session.closed = True
            session.closed_at = self.clock()
            self._session = None
        session.entries.sort(key=lambda entry: (entry["_greenapi"]["start_ms"], entry["_greenapi"]["seq"]))
        if session.path is not None:
            write_har(
                session.path,
                session.entries,
                session=session.name,
                journey=session.journey,
                capture_bodies=self.policy.capture_bodies,
                values="keyed hashes; the per-run key is never written",
                in_flight_at_close=session.in_flight,
            )
        return session

    def _begin(self) -> tuple[RecordingSession | None, int]:
        with self._lock:
            self._seq += 1
            session = self._session
            if session is not None:
                session.in_flight += 1
            return session, self._seq

    def _finish(self, session: RecordingSession | None, entry: dict[str, Any] | None) -> None:
        with self._idle:
            if session is not None:
                session.in_flight -= 1
                if entry is not None:
                    if session.closed:
                        session.late += 1
                    else:
                        session.entries.append(entry)
            self._idle.notify_all()

    # -- forwarding ---------------------------------------------------------
    def _handler_for(self, route: Route) -> type[BaseHTTPRequestHandler]:
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "greenapi-recorder"

            def _any(self) -> None:
                proxy._handle(self, route)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _any

            def log_message(self, format: str, *args: object) -> None:
                return

        return Handler

    def _handle(self, handler: BaseHTTPRequestHandler, route: Route) -> None:
        session, seq = self._begin()
        entry: dict[str, Any] | None = None
        try:
            exchange = self._forward(handler, route)
            if session is not None:
                entry = route.builder.build(
                    exchange,
                    route=route.name,
                    direction=route.direction,
                    service=route.service,
                    mode=route.mode,
                    session=session.name,
                    journey=session.journey,
                    seq=seq,
                )
        finally:
            self._finish(session, entry)

    def _read_body(self, handler: BaseHTTPRequestHandler) -> bytes:
        if "chunked" in (handler.headers.get("Transfer-Encoding") or "").lower():
            chunks = []
            while True:
                line = handler.rfile.readline(65537)
                size = int(line.split(b";", 1)[0].strip() or b"0", 16)
                if size == 0:
                    while handler.rfile.readline(65537) not in (b"\r\n", b"\n", b""):
                        pass
                    break
                chunks.append(handler.rfile.read(size))
                handler.rfile.readline(3)
            return b"".join(chunks)
        length = handler.headers.get("Content-Length")
        return handler.rfile.read(int(length)) if length else b""

    def _send_error(self, handler: BaseHTTPRequestHandler, status: int, message: str) -> bytes:
        body = json.dumps({"error": message, "source": "greenapi recorder"}).encode("utf-8")
        try:
            handler.send_response_only(status)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            if handler.command != "HEAD":
                handler.wfile.write(body)
            handler.wfile.flush()
        except OSError:
            handler.close_connection = True
        return body

    def _forward(self, handler: BaseHTTPRequestHandler, route: Route) -> Exchange:
        start = self.clock()
        method = handler.command.upper()
        raw_target = handler.path
        if "://" in raw_target:
            parts = urlsplit(raw_target)
            raw_target = parts.path + (f"?{parts.query}" if parts.query else "")
        if not raw_target.startswith("/"):
            raw_target = "/" + raw_target
        request_headers = list(handler.headers.items())
        body = self._read_body(handler)
        upstream = urlsplit(route.upstream)
        upstream_target = (upstream.path.rstrip("/") + raw_target) if upstream.path else raw_target
        url = f"{upstream.scheme}://{upstream.netloc}{upstream_target}"
        exchange = Exchange(
            method=method,
            url=url,
            request_headers=request_headers,
            request_body=body,
            start=start,
            http_version="HTTP/1.1",
            base_path=upstream.path.rstrip("/"),
        )

        if route.direction == "egress" and route.mode == "real" and is_write(method) and not self.policy.allow_writes:
            message = (
                f"Refused {method} {route.service} ({host_of(url)}): non-idempotent call to a real dependency "
                "and safety.allow_writes is false (NFR-007)."
            )
            self.refusals.append({"route": route.name, "method": method, "host": host_of(url), "reason": message})
            self.log(message)
            error_body = self._send_error(handler, 403, message)
            exchange.status, exchange.reason, exchange.refused, exchange.error = 403, "Forbidden", True, message
            exchange.response_headers = [("Content-Type", "application/json")]
            exchange.response_body = error_body
            exchange.end = self.clock()
            return exchange

        headers = [(k, v) for k, v in request_headers if k.lower() not in REQUEST_DROPPED]
        connection_type = http.client.HTTPSConnection if upstream.scheme == "https" else http.client.HTTPConnection
        kwargs: dict[str, Any] = {"timeout": self.timeout_s}
        if upstream.scheme == "https":
            kwargs["context"] = ssl.create_default_context()
        connection = connection_type(upstream.hostname, upstream.port, **kwargs)
        try:
            try:
                connection.putrequest(method, upstream_target, skip_host=True, skip_accept_encoding=True)
                connection.putheader("Host", upstream.netloc)
                for name, value in headers:
                    connection.putheader(name, value)
                if body or method in ("POST", "PUT", "PATCH"):
                    connection.putheader("Content-Length", str(len(body)))
                connection.endheaders(body or None)
                exchange.sent = self.clock()
                response = connection.getresponse()
            except (OSError, http.client.HTTPException) as error:
                message = f"Upstream {route.service} ({route.upstream}) is unreachable: {error}"
                self.failures.append({"route": route.name, "method": method, "reason": message})
                self.log(message)
                error_body = self._send_error(handler, 502, message)
                exchange.status, exchange.reason, exchange.error = 502, "Bad Gateway", message
                exchange.response_headers = [("Content-Type", "application/json")]
                exchange.response_body = error_body
                exchange.end = self.clock()
                return exchange
            exchange.first_byte = self.clock()
            self._relay(handler, route, response, exchange)
        finally:
            connection.close()
        exchange.end = self.clock()
        return exchange

    def _relay(
        self,
        handler: BaseHTTPRequestHandler,
        route: Route,
        response: http.client.HTTPResponse,
        exchange: Exchange,
    ) -> None:
        method = exchange.method
        status = response.status
        exchange.status, exchange.reason = status, response.reason
        exchange.response_headers = list(response.getheaders())
        has_body = method != "HEAD" and status not in (204, 304) and status >= 200
        length = response.getheader("Content-Length")
        chunked = False
        try:
            handler.send_response_only(status, response.reason)
            for name, value in exchange.response_headers:
                lowered = name.lower()
                if lowered in HOP_BY_HOP:
                    continue
                if lowered == "location" and value.startswith(route.upstream):
                    value = route.url + value[len(route.upstream):]
                handler.send_header(name, value)
            if has_body and length is None:
                exchange.streamed = True
                if handler.request_version == "HTTP/1.1":
                    handler.send_header("Transfer-Encoding", "chunked")
                    chunked = True
                else:
                    handler.send_header("Connection", "close")
                    handler.close_connection = True
            handler.end_headers()
            handler.wfile.flush()
        except OSError:
            exchange.client_aborted = True
            handler.close_connection = True
            return

        received = bytearray()
        try:
            if has_body:
                remaining = int(length) if length is not None else None
                while remaining is None or remaining > 0:
                    size = CHUNK if remaining is None else min(CHUNK, remaining)
                    piece = response.read1(size) if remaining is None else response.read(size)
                    if not piece:
                        break
                    received.extend(piece)
                    if remaining is not None:
                        remaining -= len(piece)
                    try:
                        if chunked:
                            handler.wfile.write(f"{len(piece):X}\r\n".encode("ascii") + piece + b"\r\n")
                        else:
                            handler.wfile.write(piece)
                        handler.wfile.flush()
                    except OSError:
                        exchange.client_aborted = True
                        handler.close_connection = True
                        break
                if chunked and not exchange.client_aborted:
                    handler.wfile.write(b"0\r\n\r\n")
                    handler.wfile.flush()
        except (OSError, http.client.HTTPException) as error:
            exchange.error = f"Upstream {route.service} broke the response: {error}"
            handler.close_connection = True
        exchange.response_body = bytes(received)


def egress_env(proxy: RecordingProxy, env_names: Mapping[str, str | None]) -> dict[str, str]:
    """``{ENV_NAME: egress URL}`` for every dependency that declares an env name."""

    values = {}
    for dependency, env_name in env_names.items():
        if env_name and dependency in proxy.routes:
            values[env_name] = proxy.routes[dependency].url
    return values


def wait_for_port(host: str, port: int, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.05)
    return False
