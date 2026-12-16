from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from greenapi import __version__
from greenapi.config import ConfigError, LoadedConfig, load_config
from greenapi.pipeline import STAGE_ORDER, run_pipeline
from greenapi.plugins import (
    PluginError,
    PluginNotFoundError,
    Registry,
    load_plugins,
)
from greenapi.run_store import RunStoreError, create_run_directory


EXIT_INVALID_INPUT = 5


class GreenApiArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_INVALID_INPUT, f"{self.prog}: error: {message}\n")


def _read_config(args: argparse.Namespace) -> LoadedConfig | None:
    flags = {"report": {"lang": args.lang}} if args.lang else None
    try:
        return load_config(
            args.config,
            profile=args.profile,
            set_values=args.set_values,
            flags=flags,
        )
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return None


def _plugin_registry(config: LoadedConfig) -> Registry:
    return load_plugins(config.values["plugins"])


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


def _csv_values(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def _add_run_options(parser: argparse.ArgumentParser, default: object) -> None:
    parser.add_argument("--only", default=default)
    parser.add_argument("--skip", default=default)
    parser.add_argument("--from", dest="from_stage", default=default)
    parser.add_argument("--to", dest="to_stage", default=default)
    parser.add_argument("--resume", type=Path, default=default)
    parser.add_argument("--baseline", type=Path, default=default)


def _parser() -> argparse.ArgumentParser:
    parser = GreenApiArgumentParser(prog="greenapi")
    parser.add_argument("--config", type=Path, default=Path("greenapi.yaml"))
    parser.add_argument("--profile")
    parser.add_argument("--set", dest="set_values", action="append", default=[])
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--lang", choices=("fr", "en"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--non-interactive", action="store_true")
    _add_run_options(parser, None)

    commands = parser.add_subparsers(dest="command")
    commands.add_parser("version", help="show the installed version")

    run = commands.add_parser("run", help="run the configured stage pipeline")
    _add_run_options(run, argparse.SUPPRESS)
    for stage_name in STAGE_ORDER:
        commands.add_parser(stage_name, help=f"run the {stage_name} stage")

    commands.add_parser("init", help="create a starter configuration")
    doctor = commands.add_parser("doctor", help="check the local environment")
    doctor.add_argument("--lab", action="store_true")
    prefetch = commands.add_parser("prefetch", help="cache offline dependencies")
    transfer = prefetch.add_mutually_exclusive_group()
    transfer.add_argument("--export", type=Path)
    transfer.add_argument("--import", dest="import_file", type=Path)

    demo = commands.add_parser("demo", help="run a guided demo")
    demo.add_argument("--cut", choices=("conf", "tia", "lab"))
    demo.add_argument("--from", dest="from_stage")
    demo.add_argument("--fallback", action="store_true")
    report = commands.add_parser("report", help="render a run report")
    report.add_argument("run_dir", nargs="?", type=Path)
    compare = commands.add_parser("compare", help="compare two runs")
    compare.add_argument("run_a", type=Path)
    compare.add_argument("run_b", type=Path)
    serve = commands.add_parser("serve", help="serve run history locally")
    serve.add_argument("--port", type=int, default=8000)
    lab = commands.add_parser("lab", help="check the hands-on lab")
    lab_commands = lab.add_subparsers(dest="lab_command", required=True)
    lab_check = lab_commands.add_parser("check")
    lab_check.add_argument("step")

    config = commands.add_parser("config", help="inspect configuration")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("validate", help="validate the configuration file")
    config_commands.add_parser("show", help="show effective configuration and origins")
    plugins = commands.add_parser("plugins", help="inspect registered plugins")
    plugin_commands = plugins.add_subparsers(dest="plugin_command", required=True)
    plugin_commands.add_parser("list", help="list registered plugins")
    parser.set_defaults(command="run")
    return parser


def _print_plugins(registry: Registry, as_json: bool) -> int:
    records = registry.list()
    if as_json:
        print(
            json.dumps(
                [
                    {
                        "kind": item.kind,
                        "name": item.name,
                        "origin": item.origin,
                        "api_version": item.api_version,
                    }
                    for item in records
                ],
                indent=2,
            )
        )
    elif records:
        for item in records:
            print(
                f"{item.kind}:{item.name} "
                f"origin={item.origin} api={item.api_version}"
            )
    else:
        print("No plugins registered.")
    return 0


def _run_stages(args: argparse.Namespace, config: LoadedConfig, only: list[str] | None) -> int:
    report_root = args.run_dir or Path(config.values["report"]["dir"])
    try:
        run = create_run_directory(
            report_root,
            config,
            tool_version=__version__,
        )
    except RunStoreError as error:
        print(str(error), file=sys.stderr)
        return 6

    def finish_with_error(error: Exception, exit_code: int) -> int:
        print(str(error), file=sys.stderr)
        run.finalize(exit_code, reasons=[str(error)])
        return exit_code

    try:
        registry = _plugin_registry(config)
        disabled = [
            name for name, enabled in config.values["stages"].items() if not enabled
        ]
        result = run_pipeline(
            registry,
            only=only,
            skip=[*(_csv_values(args.skip) or []), *disabled],
            from_stage=args.from_stage,
            to_stage=args.to_stage,
            context={
                "config": config.values,
                "run_dir": str(run.path),
                "resume": str(args.resume) if args.resume else None,
                "baseline": str(args.baseline) if args.baseline else None,
            },
            on_stage_complete=run.record_stage,
        )
    except (ImportError, PluginError) as error:
        exit_code = 6 if isinstance(error, PluginNotFoundError) else EXIT_INVALID_INPUT
        return finish_with_error(error, exit_code)

    run.finalize(result.exit_code, observers={"runner": "ok"})
    stage_results = [
        {
            "stage": name,
            "status": stage.status,
            "message": stage.message,
            "next_command": stage.next_command,
            "exit_code": stage.exit_code,
        }
        for name, stage in result.stages
    ]
    if args.json:
        print(
            json.dumps(
                {
                    "run_id": run.run_id,
                    "run_dir": str(run.path),
                    "stages": stage_results,
                    "exit_code": result.exit_code,
                },
                indent=2,
            )
        )
    else:
        print(f"Run directory: {run.path}")
        for stage in stage_results:
            print(f"{stage['stage']}: {stage['status']} - {stage['message']}")
            if stage["next_command"]:
                print(f"  Next: {stage['next_command']}")
        print(f"Exit code: {result.exit_code}")
    return result.exit_code


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command is None:
        args.command = "run"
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
    if args.command == "plugins":
        config = _read_config(args)
        if config is None:
            return EXIT_INVALID_INPUT
        try:
            return _print_plugins(_plugin_registry(config), args.json)
        except (ImportError, PluginError) as error:
            print(str(error), file=sys.stderr)
            return EXIT_INVALID_INPUT
    if args.command == "run":
        config = _read_config(args)
        if config is None:
            return EXIT_INVALID_INPUT
        return _run_stages(args, config, _csv_values(args.only))
    if args.command in STAGE_ORDER:
        config = _read_config(args)
        if config is None:
            return EXIT_INVALID_INPUT
        return _run_stages(args, config, [args.command])
    print(f"Command {args.command!r} is not implemented in this release.", file=sys.stderr)
    return 6
