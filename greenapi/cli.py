from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from greenapi import __version__
from greenapi.config import ConfigError, LoadedConfig, load_config


EXIT_INVALID_INPUT = 5


def _read_config(args: argparse.Namespace) -> LoadedConfig | None:
    try:
        return load_config(
            args.config,
            profile=args.profile,
            set_values=args.set_values,
        )
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return None


def _iter_config_values(value: object, path: str = "") -> list[tuple[str, object]]:
    if isinstance(value, dict) and value:
        values: list[tuple[str, object]] = []
        for key, child in sorted(value.items()):
            child_path = f"{path}.{key}" if path else key
            values.extend(_iter_config_values(child, child_path))
        return values
    return [(path, value)]


def _show_config(config: LoadedConfig, as_json: bool) -> int:
    values = config.redacted()
    if as_json:
        print(
            json.dumps(
                {"values": values, "origins": config.origins},
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    for path, value in _iter_config_values(values):
        origin = config.origins.get(path, "inherited")
        rendered = json.dumps(value, ensure_ascii=False, sort_keys=True)
        print(f"{path} = {rendered}  [{origin}]")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="greenapi")
    parser.add_argument("--config", type=Path, default=Path("greenapi.yaml"))
    parser.add_argument("--profile")
    parser.add_argument("--set", dest="set_values", action="append", default=[])
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version", help="show the installed version")

    config = commands.add_parser("config", help="inspect configuration")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("validate", help="validate the configuration file")
    config_commands.add_parser("show", help="show effective configuration and origins")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "config":
        config = _read_config(args)
        if config is None:
            return EXIT_INVALID_INPUT
        if args.config_command == "validate":
            print(f"Configuration is valid: {config.path}")
            return 0
        if args.config_command == "show":
            return _show_config(config, args.json)
    return EXIT_INVALID_INPUT
