"""Golden-file helpers: compare normalised outputs, refresh only on request.

Refresh with ``pytest --update-goldens`` (or ``GREENAPI_UPDATE_GOLDENS=1``)
and record the reason in the changes record.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

GOLDENS = Path(__file__).resolve().parents[1] / "goldens"
_TIMESTAMP_KEYS = {"timestamp", "started_at", "ended_at", "date"}
_ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?")


def updating() -> bool:
    return os.environ.get("GREENAPI_UPDATE_GOLDENS") == "1"


def normalise(value: Any, replacements: dict[str, str] | None = None) -> Any:
    replacements = replacements or {}
    if isinstance(value, dict):
        return {
            key: ("<timestamp>" if key in _TIMESTAMP_KEYS and isinstance(child, str) else normalise(child, replacements))
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [normalise(child, replacements) for child in value]
    if isinstance(value, str):
        return normalise_text(value, replacements)
    return value


def normalise_text(text: str, replacements: dict[str, str] | None = None) -> str:
    for old, new in (replacements or {}).items():
        text = text.replace(old, new)
    # Keep goldens identical on Windows: separators after a replaced root.
    text = re.sub(r"(<root>|<out>)([^\s\"']*)", lambda m: m.group(1) + m.group(2).replace("\\", "/"), text)
    return _ISO_RE.sub("<timestamp>", text)


def check_json(name: str, value: Any) -> None:
    path = GOLDENS / name
    rendered = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if updating() or not path.exists():
        if not updating():
            raise AssertionError(f"Golden {path} is missing; run pytest --update-goldens and review it.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rendered, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    assert rendered == expected, f"Output differs from golden {path}; refresh with pytest --update-goldens after review."


def check_text(name: str, text: str) -> None:
    path = GOLDENS / name
    if updating():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return
    if not path.exists():
        raise AssertionError(f"Golden {path} is missing; run pytest --update-goldens and review it.")
    assert text == path.read_text(encoding="utf-8"), (
        f"Output differs from golden {path}; refresh with pytest --update-goldens after review."
    )
