"""Helpers shared by the built-in stages: run-folder artefacts and messages."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

import yaml

from greenapi.pipeline import STAGE_ORDER

MODEL_FILE = "arazzo/model.json"


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_yaml(path: Path, value: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    return path


def relative(path: Path | str, start: Path | str) -> str:
    """``path`` relative to ``start`` with forward slashes; absolute when on another drive."""

    try:
        return Path(os.path.relpath(Path(path).resolve(), Path(start).resolve())).as_posix()
    except ValueError:
        return Path(path).resolve().as_posix()


def run_path(run_dir: Path, path: Path) -> str:
    return relative(path, run_dir)


def recording_path(run_dir: Path, journey: str, kind: str) -> Path:
    return run_dir / "recordings" / f"{journey}.{kind}.har"


def replay_state_path(run_dir: Path, journey: str) -> Path:
    return run_dir / "recordings" / f"{journey}.replay.json"


def next_stage(stage: str) -> str | None:
    index = STAGE_ORDER.index(stage)
    return STAGE_ORDER[index + 1] if index + 1 < len(STAGE_ORDER) else None


def next_command(stage: str, run_dir: Path) -> str:
    following = next_stage(stage)
    if following is None:
        return f"greenapi report {run_dir}"
    return f"greenapi {following} --resume {run_dir}"


def model_state(run_dir: Path) -> dict[str, Any]:
    return read_json(run_dir / MODEL_FILE, {}) or {}


def plural(count: int, word: str, many: str | None = None) -> str:
    if count == 1:
        return f"{count} {word}"
    if many is None:
        many = word[:-1] + "ies" if word.endswith("y") and word[-2:-1] not in "aeiou" else word + "s"
    return f"{count} {many}"


def journey_ids(config: Mapping[str, Any]) -> list[str]:
    return [str(journey["id"]) for journey in config.get("journeys") or []]
