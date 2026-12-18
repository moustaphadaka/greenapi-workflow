"""A fake target service: answers its health URL and echoes its wiring.

Usage: python fake_target.py PORT [--exit-early]
"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


def main(argv: list[str]) -> int:
    port = int(argv[0])
    if "--exit-early" in argv:
        print("boom: missing configuration", flush=True)
        return 3

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/actuator/health":
                body = b'{"status":"UP"}'
            elif self.path == "/wiring":
                body = json.dumps({k: v for k, v in os.environ.items() if k.endswith("_URL") or k.startswith(("OTEL_", "JAVA_"))}).encode()
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            print(format % args, flush=True)

    print(f"fake target listening on {port}", flush=True)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
