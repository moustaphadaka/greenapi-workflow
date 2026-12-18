"""A fake ``docker``/``podman`` command for container tests.

Each call is appended to the JSON Lines file named by FAKE_RUNTIME_LOG; the
behaviour comes from the JSON file named by FAKE_RUNTIME_STATE.
"""

from __future__ import annotations

import json
import os
import sys


def main(argv: list[str]) -> int:
    with open(os.environ["FAKE_RUNTIME_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(argv) + "\n")
    state_path = os.environ.get("FAKE_RUNTIME_STATE")
    state = json.load(open(state_path, encoding="utf-8")) if state_path and os.path.exists(state_path) else {}
    command = argv[0] if argv else ""
    if command == "info":
        return 1 if state.get("info_fail") else 0
    if command == "run":
        if state.get("fail_run"):
            print(state["fail_run"], file=sys.stderr)
            return 125
        print("c0ffee" * 10)
        return 0
    if command == "ps":
        for row in state.get("ps", []):
            print("\t".join(row))
        return 0
    if command == "logs":
        print(f"log of {argv[1]}")
        return 0
    if command == "image":
        return 0 if argv[2] in state.get("images", []) else 1
    if command in ("rm", "pull"):
        return 0
    print(f"unknown command {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
