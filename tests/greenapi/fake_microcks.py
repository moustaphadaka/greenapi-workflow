"""In-process fake of the Microcks API subset greenapi uses.

Implements artifact upload (OpenAPI as main artefact; APIExamples and HAR as
secondary artefacts), service listing and deletion, resources, invocation
metrics with an optional flush delay, health, and REST mocks dispatched by
example name the way Microcks does for URI parts.
"""

from __future__ import annotations

import json
import re
import threading
import time
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

import yaml

METHODS = ("get", "put", "post", "delete", "patch", "head", "options")


def _template_regex(template: str) -> tuple[re.Pattern[str], list[str]]:
    names = re.findall(r"\{([^}/]+)\}", template)
    pattern = "^" + re.sub(r"\\\{[^}/]+\\\}", "([^/]+)", re.escape(template)) + "$"
    return re.compile(pattern), names


class FakeMicrocks:
    def __init__(self, *, flush_delay_s: float = 0.0) -> None:
        self.flush_delay_s = flush_delay_s
        self.services: dict[str, dict[str, Any]] = {}
        self.resources: dict[str, list[dict[str, Any]]] = {}
        self.operations: dict[str, list[dict[str, Any]]] = {}
        self.calls: list[tuple[str, float]] = []
        self.uploads: list[tuple[str, bool]] = []
        self.deleted: list[str] = []
        self.fail_delete = False
        self._lock = threading.Lock()
        self._next_id = 1
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- lifecycle -------------------------------------------------------
    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def start(self, port: int = 0) -> "FakeMicrocks":
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _any(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                status, headers, payload = fake.handle(self.command, self.path, dict(self.headers.items()), body)
                self.send_response_only(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _any

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def __enter__(self) -> "FakeMicrocks":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # -- model -----------------------------------------------------------
    def register(self, document: dict[str, Any], content: str) -> dict[str, Any]:
        info = document.get("info") or {}
        name, version = str(info.get("title")), str(info.get("version"))
        labels = ((info.get("x-microcks") or {}).get("labels")) or {}
        with self._lock:
            for service in self.services.values():
                if service["name"] == name and service["version"] == version:
                    service_id = service["id"]
                    break
            else:
                service_id = f"svc-{self._next_id}"
                self._next_id += 1
            service = {"id": service_id, "name": name, "version": version, "type": "REST",
                       "metadata": {"labels": dict(labels)}, "operations": []}
            operations = []
            for path, item in (document.get("paths") or {}).items():
                for method in METHODS:
                    operation = (item or {}).get(method)
                    if not isinstance(operation, dict):
                        continue
                    regex, names = _template_regex(path)
                    parameters = [*((item or {}).get("parameters") or []), *(operation.get("parameters") or [])]
                    query_names = [str(p.get("name")) for p in parameters if isinstance(p, dict) and p.get("in") == "query"]
                    examples = self._openapi_examples(operation, (item or {}).get("parameters") or [])
                    delay_ms = float(((operation.get("x-microcks-operation") or {}).get("delay")) or 0)
                    operations.append({"method": method.upper(), "path": path, "regex": regex, "names": names,
                                       "query_names": query_names, "examples": examples, "delay_ms": delay_ms})
                    service["operations"].append({"name": f"{method.upper()} {path}", "method": method.upper()})
            self.services[service_id] = service
            self.operations[service_id] = operations
            self.resources[service_id] = [{"name": f"{name}-{version}.yaml", "type": "OPEN_API_SPEC", "content": content}]
            return service

    @staticmethod
    def _openapi_examples(operation: dict[str, Any], shared: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        examples: dict[str, dict[str, Any]] = {}
        for code, response in (operation.get("responses") or {}).items():
            for media, content in ((response or {}).get("content") or {}).items():
                for name, example in ((content or {}).get("examples") or {}).items():
                    headers = {}
                    for header, spec in ((response or {}).get("headers") or {}).items():
                        header_example = ((spec or {}).get("examples") or {}).get(name)
                        if isinstance(header_example, dict) and "value" in header_example:
                            headers[header] = str(header_example["value"])
                    examples[name] = {"params": {}, "status": int(code) if str(code).isdigit() else 200,
                                      "media": media, "body": (example or {}).get("value"), "headers": headers}
        for parameter in [*shared, *(operation.get("parameters") or [])]:
            for name, example in ((parameter or {}).get("examples") or {}).items():
                if name in examples and isinstance(example, dict):
                    examples[name]["params"][parameter.get("name")] = str(example.get("value"))
        return examples

    def _find_service(self, name: str, version: str) -> dict[str, Any] | None:
        for service in self.services.values():
            if service["name"] == name and service["version"] == version:
                return service
        return None

    def add_api_examples(self, document: dict[str, Any]) -> str:
        metadata = document.get("metadata") or {}
        service = self._find_service(str(metadata.get("name")), str(metadata.get("version")))
        if service is None:
            raise KeyError("unknown service")
        for key, examples in (document.get("operations") or {}).items():
            method, _, path = key.partition(" ")
            for operation in self.operations[service["id"]]:
                if operation["method"] == method and operation["path"] == path:
                    for name, example in (examples or {}).items():
                        response = example.get("response") or {}
                        params = (example.get("request") or {}).get("parameters") or {}
                        operation["examples"][name] = {
                            "params": {k: str(v) for k, v in params.items()},
                            "status": int(response.get("status") or 200),
                            "media": response.get("mediaType") or "application/json",
                            "body": response.get("body"),
                            "headers": {k: str(v) for k, v in (response.get("headers") or {}).items()},
                        }
        return f"{service['name']}:{service['version']}"

    def add_har(self, document: dict[str, Any]) -> str:
        comment = document["log"].get("comment") or ""
        fields = dict(line.split(": ", 1) for line in comment.splitlines() if ": " in line)
        name, _, version = fields["microcksId"].rpartition(":")
        service = self._find_service(name, version)
        if service is None:
            raise KeyError("unknown service")
        prefix = fields.get("apiPrefix", "")
        for index, entry in enumerate(document["log"]["entries"]):
            request, response = entry["request"], entry["response"]
            path = urlsplit(request["url"]).path
            if prefix and path.startswith(prefix):
                path = path[len(prefix):]
            for operation in self.operations[service["id"]]:
                match = operation["regex"].match(path)
                if operation["method"] == request["method"] and match:
                    text = (response.get("content") or {}).get("text")
                    operation["examples"][f"har-{index}"] = {
                        "params": dict(zip(operation["names"], (unquote(g) for g in match.groups()))),
                        "status": response["status"],
                        "media": (response.get("content") or {}).get("mimeType") or "application/json",
                        "body": json.loads(text) if text else None,
                        "headers": {},
                    }
        return f"{name}:{version}"

    # -- HTTP --------------------------------------------------------------
    def handle(self, method: str, raw_path: str, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
        parts = urlsplit(raw_path)
        path = parts.path
        if path == "/api/health":
            return self._json(200, {"status": "UP"})
        if path == "/api/artifact/upload" and method == "POST":
            return self._upload(parts.query, headers, body)
        if path == "/api/services" and method == "GET":
            return self._json(200, [
                {k: v for k, v in service.items()} for service in self.services.values()
            ])
        match = re.match(r"^/api/services/([^/]+)$", path)
        if match and method == "DELETE":
            service_id = unquote(match.group(1))
            if self.fail_delete or service_id not in self.services:
                return self._json(500 if self.fail_delete else 404, {"error": "cannot delete"})
            self.services.pop(service_id)
            self.operations.pop(service_id, None)
            self.deleted.append(service_id)
            return self._json(200, {})
        match = re.match(r"^/api/resources/service/([^/]+)$", path)
        if match:
            return self._json(200, self.resources.get(unquote(match.group(1)), []))
        match = re.match(r"^/api/metrics/invocations/([^/]+)/([^/]+)$", path)
        if match:
            key = f"{unquote(match.group(1))}:{unquote(match.group(2))}"
            horizon = time.time() - self.flush_delay_s
            with self._lock:
                count = sum(1 for call_key, stamp in self.calls if call_key == key and stamp <= horizon)
            return self._json(200, {"serviceName": key.rsplit(":", 1)[0], "dailyCount": count})
        match = re.match(r"^/rest/([^/]+)/([^/]+)(/.*)?$", path)
        if match:
            return self._mock(method, unquote(match.group(1)), unquote(match.group(2)), match.group(3) or "/", parts.query)
        return self._json(404, {"error": f"no route {path}"})

    def _upload(self, query: str, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, str], bytes]:
        main = dict(parse_qsl(query)).get("mainArtifact", "true") == "true"
        content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), "")
        message = BytesParser(policy=email_policy).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + body
        )
        part = next(iter(message.iter_parts()))
        filename = part.get_filename() or "artifact"
        content = part.get_payload(decode=True).decode("utf-8")
        self.uploads.append((filename, main))
        try:
            if filename.endswith(".har"):
                return 201, {"Content-Type": "text/plain"}, self.add_har(json.loads(content)).encode()
            document = yaml.safe_load(content)
            if isinstance(document, dict) and document.get("kind") == "APIExamples":
                return 201, {"Content-Type": "text/plain"}, self.add_api_examples(document).encode()
            if not main:
                return 400, {"Content-Type": "text/plain"}, b"secondary artifact must be APIExamples or HAR"
            service = self.register(document, content)
        except (KeyError, ValueError, yaml.YAMLError) as error:
            return 400, {"Content-Type": "text/plain"}, f"invalid artifact: {error}".encode()
        return 201, {"Content-Type": "text/plain"}, f"{service['name']}:{service['version']}".encode()

    def _mock(self, method: str, name: str, version: str, path: str, query: str) -> tuple[int, dict[str, str], bytes]:
        service = self._find_service(name, version)
        if service is None:
            return self._json(404, {"error": f"no service {name}:{version}"})
        with self._lock:
            self.calls.append((f"{name}:{version}", time.time()))
        for operation in self.operations[service["id"]]:
            match = operation["regex"].match(path)
            if operation["method"] != method or not match:
                continue
            values = {**dict(zip(operation["names"], (unquote(g) for g in match.groups()))), **dict(parse_qsl(query))}
            chosen = None
            # URI_ELEMENTS dispatching: path parameters and the declared query parameters must all match.
            declared = [*operation["names"], *operation.get("query_names", [])]
            criteria = {k: v for k, v in values.items() if k in declared}
            if operation.get("query_names"):
                for example in operation["examples"].values():
                    params = {k: v for k, v in example["params"].items() if k in declared}
                    if params and params == criteria:
                        chosen = example
                        break
            for example in operation["examples"].values() if chosen is None else ():
                params = {k: v for k, v in example["params"].items() if k in operation["names"]}
                if params and all(values.get(k) == v for k, v in params.items()):
                    chosen = example
                    break
            if chosen is None and len(operation["examples"]) == 1:
                chosen = next(iter(operation["examples"].values()))
            if chosen is None:
                return self._json(400, {"error": f"no example matches {method} {path}"})
            if operation.get("delay_ms"):
                time.sleep(operation["delay_ms"] / 1000.0)
            body = chosen["body"]
            payload = json.dumps(body).encode() if "json" in chosen["media"] else str(body or "").encode()
            return chosen["status"], {"Content-Type": chosen["media"], **chosen["headers"]}, payload
        return self._json(404, {"error": f"no operation {method} {path}"})

    @staticmethod
    def _json(status: int, value: Any) -> tuple[int, dict[str, str], bytes]:
        return status, {"Content-Type": "application/json"}, json.dumps(value).encode()
