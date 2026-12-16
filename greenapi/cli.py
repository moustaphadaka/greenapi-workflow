from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

import yaml

from greenapi import __version__


EXIT_INVALID_INPUT = 5


def _validate_config(path: Path) -> int:
    try:
        with path.open(encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
    except OSError as error:
        print(f"Cannot read configuration file {path}: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except yaml.YAMLError as error:
        print(f"Invalid YAML in {path}: {error}", file=sys.stderr)
        return EXIT_INVALID_INPUT

    if not isinstance(config, dict):
        print(f"Configuration in {path} must be a YAML mapping.", file=sys.stderr)
        return EXIT_INVALID_INPUT
    version = config.get("version")
    if type(version) is not int or version != 1:
        print(f"Configuration in {path} must set version: 1.", file=sys.stderr)
        return EXIT_INVALID_INPUT

    print(f"Configuration is valid: {path}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="greenapi")
    parser.add_argument("--config", type=Path, default=Path("greenapi.yaml"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version", help="show the installed version")

    config = commands.add_parser("config", help="inspect configuration")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("validate", help="validate the configuration file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "config" and args.config_command == "validate":
        return _validate_config(args.config)
    return EXIT_INVALID_INPUT
