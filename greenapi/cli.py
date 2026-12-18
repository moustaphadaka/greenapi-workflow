from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from greenapi import __version__
from greenapi.config import ConfigError, LoadedConfig, load_config
from greenapi.pipeline import STAGE_ORDER
from greenapi.plugins import (
    PluginError,
    Registry,
)


EXIT_INVALID_INPUT = 5
DEFAULT_CONFIG = Path("greenapi.yaml")


class GreenApiArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_INVALID_INPUT, f"{self.prog}: error: {message}\n")


def demo_config_path() -> Path:
    from greenapi.season1 import season1_root

    return season1_root() / "samples" / "journey-demo" / "greenapi.yaml"


def _config_path(args: argparse.Namespace) -> Path:
    """The demo and lab profiles need no configuration file: they use the bundled demo (P10-T01, P13-T01)."""

    if args.profile in ("demo", "lab") and args.config == DEFAULT_CONFIG and not DEFAULT_CONFIG.exists():
        return demo_config_path()
    return args.config


def _read_config(args: argparse.Namespace) -> LoadedConfig | None:
    flags = {"report": {"lang": args.lang}} if args.lang else None
    try:
        return load_config(
            _config_path(args),
            profile=args.profile,
            set_values=args.set_values,
            flags=flags,
        )
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return None


def _plugin_registry(config: LoadedConfig) -> Registry:
    from greenapi.orchestrator import build_registry

    return build_registry(config)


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


def _add_global_options(parser: argparse.ArgumentParser, *, after_command: bool = False) -> None:
    """The contract's global options (P02-T02), written before the command.

    They are also accepted after the command, an extension: there an option overrides
    the same option written before the command and, left out, changes nothing (its
    default is SUPPRESS); ``--set`` values from both places all apply, the later last.
    """

    def unset(default: object) -> object:
        return argparse.SUPPRESS if after_command else default

    target = parser.add_argument_group("global options", "also accepted before the command") if after_command else parser
    target.add_argument("--config", type=Path, default=unset(DEFAULT_CONFIG))
    target.add_argument("--profile", default=unset(None))
    target.add_argument("--set", dest="set_values_after" if after_command else "set_values", action="append",
                        default=unset([]), metavar="SET_VALUES")
    target.add_argument("--run-dir", type=Path, default=unset(None))
    target.add_argument("--lang", choices=("fr", "en"), default=unset(None))
    target.add_argument("--json", action="store_true", default=unset(False))
    target.add_argument("--verbose", action="store_true", default=unset(False))
    target.add_argument("--non-interactive", action="store_true", default=unset(False))
    target.add_argument("--no-open", action="store_true", default=unset(False), help="do not open the dashboard")


def _leaf_parsers(parser: argparse.ArgumentParser) -> list[argparse.ArgumentParser]:
    groups = [action for action in parser._actions if isinstance(action, argparse._SubParsersAction)]
    if not groups:
        return [parser]
    leaves: dict[int, argparse.ArgumentParser] = {}
    for group in groups:
        for sub in group.choices.values():
            for leaf in _leaf_parsers(sub):
                leaves.setdefault(id(leaf), leaf)
    return list(leaves.values())


def _parser() -> argparse.ArgumentParser:
    parser = GreenApiArgumentParser(prog="greenapi")
    _add_global_options(parser)
    _add_run_options(parser, None)

    commands = parser.add_subparsers(dest="command")
    commands.add_parser("version", help="show the installed version")

    run = commands.add_parser("run", help="run the configured stage pipeline")
    _add_run_options(run, argparse.SUPPRESS)
    for stage_name in STAGE_ORDER:
        stage = commands.add_parser(stage_name, help=f"run the {stage_name} stage")
        stage.add_argument("--resume", type=Path, default=argparse.SUPPRESS, metavar="RUN_DIR",
                           help="run folder to continue (default: the latest run)")
        stage.add_argument("--baseline", type=Path, default=argparse.SUPPRESS, metavar="FILE",
                           help="reference journeys-report.json for the regression rules")

    init = commands.add_parser("init", help="write a greenapi.yaml for an existing API")
    init.add_argument("--dir", type=Path, default=Path("."), help="project folder to inspect (default: current folder)")
    init.add_argument("--force", action="store_true", help="replace an existing configuration file")
    doctor = commands.add_parser("doctor", help="check the local environment")
    doctor.add_argument("--lab", action="store_true")
    clean = commands.add_parser("clean", help="delete raw recordings and traces kept by earlier runs")
    clean.add_argument("--all-runs", action="store_true", help="also delete the run folders themselves")
    prefetch = commands.add_parser("prefetch", help="cache offline dependencies")
    transfer = prefetch.add_mutually_exclusive_group()
    transfer.add_argument("--export", type=Path, metavar="FILE", help="write the offline bundle to FILE")
    transfer.add_argument("--import", dest="import_file", type=Path, metavar="FILE", help="restore an offline bundle")
    prefetch.add_argument("--include", type=Path, action="append", default=[], metavar="PATH",
                          help="with --export: also bundle this file or folder (repeatable)")
    prefetch.add_argument("--skip-images", action="store_true", help="leave the container images out")
    prefetch.add_argument("--skip-wheels", action="store_true", help="do not download wheels")

    demo = commands.add_parser("demo", help="play the bundled demo journey with the talks' cuts")
    demo.add_argument("--cut", choices=("conf", "tia", "lab"), default="conf", help="talk cut (default: conf)")
    demo.add_argument("--from", dest="from_stage", choices=STAGE_ORDER, help="continue the latest demo run at this stage")
    demo.add_argument("--fallback", action="store_true", help="show the pre-generated runs of the cut, labelled as such")
    demo.add_argument("--make-fallback", action="store_true", help="produce the pre-generated runs of the cut")
    demo.add_argument("--lab-duration", choices=("3h", "2h"), default="3h", help="Lab variant (2h drops step 6)")
    demo.add_argument("--twin", action="store_true", help="use the Python twin instead of the Spring Boot orchestrator")
    demo.add_argument("--cue-sheet", action="store_true", help="print the cut's cue sheet (Markdown) and exit")
    report = commands.add_parser("report", help="render the dashboard and summary of a run again")
    report.add_argument("run_folder", nargs="?", type=Path, metavar="RUN_DIR", help="run folder (default: the latest run)")
    report.add_argument("--open", action="store_true", help="open the dashboard in a browser")
    compare = commands.add_parser("compare", help="compare two runs (A is the baseline)")
    compare.add_argument("run_a", help="run folder, journeys-report.json or run id")
    compare.add_argument("run_b", help="run folder, journeys-report.json or run id")
    serve = commands.add_parser("serve", help="serve run history locally")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--bind", help="address to bind (default: safety.bind, 127.0.0.1)")
    serve.add_argument("--root", type=Path, help="reports folder (default: report.dir)")
    lab = commands.add_parser("lab", help="check the hands-on lab")
    lab_commands = lab.add_subparsers(dest="lab_command", required=True)
    lab_check = lab_commands.add_parser("check", help="verify a Lab checkpoint from the run history")
    lab_check.add_argument("step", help="0 (environment) to 6")
    lab_check.add_argument("--file", type=Path, help="annotated signal list for step 2 (default: signals.md)")

    config = commands.add_parser("config", help="inspect configuration")
    config_commands = config.add_subparsers(dest="config_command", required=True)
    config_commands.add_parser("validate", help="validate the configuration file")
    config_commands.add_parser("show", help="show effective configuration and origins")
    plugins = commands.add_parser("plugins", help="inspect registered plugins")
    plugin_commands = plugins.add_subparsers(dest="plugin_command", required=True)
    plugin_commands.add_parser("list", help="list registered plugins")
    for leaf in _leaf_parsers(parser):
        _add_global_options(leaf, after_command=True)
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


def _interactive(args: argparse.Namespace, config: LoadedConfig) -> bool:
    if args.non_interactive or config.values["profile"] == "ci":
        return False
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def _run_stages(args: argparse.Namespace, config: LoadedConfig, only: list[str] | None) -> int:
    from greenapi.orchestrator import RunOptions, execute

    single = args.command if args.command in STAGE_ORDER else None
    options = RunOptions(
        only=only,
        skip=_csv_values(args.skip) or [],
        from_stage=args.from_stage,
        to_stage=args.to_stage,
        resume=args.resume,
        baseline=args.baseline,
        run_root=args.run_dir,
        json_output=args.json or config.values["profile"] == "ci",
        interactive=_interactive(args, config),
        open_report=False if args.no_open else None,
        single_stage=single,
    )
    return execute(config, options)


def _doctor(args: argparse.Namespace, config: LoadedConfig) -> int:
    from greenapi.doctor import DEFAULT_REGISTRY, DoctorContext, overall, render, to_json

    results = DEFAULT_REGISTRY.run(DoctorContext(config=config.values, lab=args.lab))
    print(to_json(results) if args.json else render(results))
    code = overall(results)[1]
    if args.lab and code == 0 and not args.json:
        from greenapi.lab import READY

        print(READY)
    return code


def _lab(args: argparse.Namespace) -> int:
    from greenapi.doctor import DEFAULT_REGISTRY, CheckResult, DoctorContext, render
    from greenapi.errors import GreenapiError
    from greenapi.lab import LabContext, check

    config = _read_config(args)
    if config is None:
        return EXIT_INVALID_INPUT
    captured: list[CheckResult] = []

    def doctor() -> list[CheckResult]:
        captured.extend(DEFAULT_REGISTRY.run(DoctorContext(config=config.values, lab=True)))
        return captured

    context = LabContext(
        reports_root=_reports_root(args, config),
        signals_file=args.file,
        search=[Path.cwd(), Path(config.path).parent],
        doctor=doctor,
    )
    try:
        result = check(args.step, context)
    except GreenapiError as error:
        print(error.describe(), file=sys.stderr)
        return error.exit_code
    code = 0 if result.status == "pass" else result.exit_code
    if args.json:
        print(json.dumps({**result.to_json(), "exit_code": code, "doctor": [item.to_json() for item in captured]}, indent=2))
        return code
    if captured:
        print(render(captured))
    print(f"[{result.status}] {result.name}: {result.message}")
    if result.fix and result.status != "pass":
        print(f"       fix: {result.fix}")
    return code


def _clean(args: argparse.Namespace, config: LoadedConfig) -> int:
    import shutil

    from greenapi.run_store import purge_raw_artifacts

    root = (args.run_dir or Path(config.values["report"]["dir"])).expanduser().resolve()
    removed = purge_raw_artifacts(root)
    print(f"Removed raw data: {', '.join(removed) if removed else 'nothing to remove'}")
    if args.all_runs and (root / "runs").is_dir():
        shutil.rmtree(root / "runs")
        for name in ("index.json", "latest.json"):
            (root / name).unlink(missing_ok=True)
        print(f"Removed every run folder under {root}")
    return 0


def _reports_root(args: argparse.Namespace, config: LoadedConfig | None) -> Path:
    if getattr(args, "root", None):
        return Path(args.root).expanduser().resolve()
    if args.run_dir:
        return Path(args.run_dir).expanduser().resolve()
    if config is not None:
        return Path(config.values["report"]["dir"]).expanduser().resolve()
    return (Path("reports") / "greenapi").resolve()


def _optional_config(args: argparse.Namespace) -> LoadedConfig | None:
    """The configuration when one is available; report, compare and serve also work without it."""

    path = _config_path(args)
    if not path.exists():
        return None
    return _read_config(args)


def _report(args: argparse.Namespace) -> int:
    from greenapi.errors import GreenapiError
    from greenapi.render import render_run
    from greenapi.run_store import latest_run

    config = _optional_config(args)
    run_dir = args.run_folder
    if run_dir is None:
        run_dir = latest_run(_reports_root(args, config))
        if run_dir is None:
            print("No run found: pass a run folder or start greenapi run.", file=sys.stderr)
            return EXIT_INVALID_INPUT
    registry = None
    if config is not None:
        try:
            registry = _plugin_registry(config)
        except (ImportError, PluginError) as error:
            print(f"Plugins not loaded ({error}); rendering with the built-in renderers.", file=sys.stderr)
    try:
        dashboard = render_run(run_dir, lang=args.lang, registry=registry, err=sys.stderr)
    except GreenapiError as error:
        print(error.describe(), file=sys.stderr)
        return error.exit_code
    summary = Path(run_dir) / "summary.md"
    if args.json:
        print(json.dumps({"dashboard": str(dashboard) if dashboard else None, "summary": str(summary)}, indent=2))
    else:
        print(f"Dashboard: {dashboard}")
        print(f"Summary: {summary}")
    if args.open and dashboard is not None and not args.no_open:
        import webbrowser

        webbrowser.open(dashboard.resolve().as_uri())
    return 0


def _load_report_argument(value: str, root: Path) -> dict:
    from greenapi.errors import InputError

    candidate = Path(value).expanduser()
    if candidate.is_dir():
        candidate = candidate / "journeys-report.json"
    elif not candidate.exists() and (root / "runs" / value).is_dir():
        candidate = root / "runs" / value / "journeys-report.json"
    try:
        return json.loads(candidate.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise InputError(f"No journeys report for {value!r}.", fix="Pass a run folder, a journeys-report.json or a run id under report.dir/runs.") from error
    except (OSError, ValueError) as error:
        raise InputError(f"{candidate} cannot be read: {error}") from error


def _compare(args: argparse.Namespace) -> int:
    from greenapi.analysis.compare import compare_reports, render_comparison
    from greenapi.errors import GreenapiError

    root = _reports_root(args, _optional_config(args))
    try:
        report_a = _load_report_argument(args.run_a, root)
        report_b = _load_report_argument(args.run_b, root)
    except GreenapiError as error:
        print(error.describe(), file=sys.stderr)
        return error.exit_code
    comparison = compare_reports(report_a, report_b)
    print(json.dumps(comparison, indent=2, ensure_ascii=False) if args.json else render_comparison(comparison))
    return 0


def _serve(args: argparse.Namespace) -> int:
    from greenapi.serve import HistoryServer, warning_for

    config = _optional_config(args)
    bind = args.bind or (config.values["safety"].get("bind") if config is not None else None) or "127.0.0.1"
    lang = args.lang or (config.values["report"].get("lang") if config is not None else None) or "fr"
    root = _reports_root(args, config)
    warning = warning_for(bind)
    if warning:
        print(warning, file=sys.stderr)
    server = HistoryServer(root, bind=bind, port=args.port, lang=lang, verbose=args.verbose)
    try:
        server._server = server._make()  # bind now, so the printed URL has the real port
    except OSError as error:
        print(f"Cannot serve on {bind}:{args.port}: {error}", file=sys.stderr)
        return 6
    print(f"Serving {root} on {server.url} (Ctrl+C to stop)")
    try:
        server._server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server._server.server_close()
    return 0


def _demo(args: argparse.Namespace) -> int:
    from greenapi.demo import DemoSettings, cue_sheet, install_fallback, make_fallback, play
    from greenapi.errors import GreenapiError
    from greenapi.observers.containers import user_cache_dir

    if args.cue_sheet:
        sys.stdout.write(cue_sheet(args.cut))
        return 0
    config_path = args.config if args.config != DEFAULT_CONFIG else demo_config_path()
    settings = DemoSettings(
        config_path=Path(config_path).resolve(),
        profile=args.profile or "demo",
        set_values=args.set_values,
        lang=args.lang,
        twin=True if args.twin else None,
    )
    interactive = not args.non_interactive and sys.stdin.isatty()
    try:
        if args.fallback:
            config = load_config(settings.config_path, profile=settings.profile, set_values=list(settings.set_values))
            root = args.run_dir or Path(config.values["report"]["dir"])
            installed = install_fallback(args.cut, settings.config_path.parent, root,
                                         lang=args.lang or config.values["report"].get("lang"),
                                         extra_roots=[user_cache_dir() / "files"])
            for folder in installed:
                print(f"Pre-generated run (rapport pré-généré): {folder / 'dashboard.html'}")
            if installed and interactive and not args.no_open:
                import webbrowser

                webbrowser.open((installed[0] / "dashboard.html").resolve().as_uri())
            return 0
        if args.make_fallback:
            make_fallback(args.cut, settings, lab_duration=args.lab_duration)
            return 0
        return play(args.cut, settings, from_stage=args.from_stage, lab_duration=args.lab_duration,
                    interactive=interactive, run_root=args.run_dir)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return EXIT_INVALID_INPUT
    except GreenapiError as error:
        print(error.describe(), file=sys.stderr)
        return error.exit_code


def _init(args: argparse.Namespace) -> int:
    from greenapi.doctor import overall, render
    from greenapi.errors import GreenapiError
    from greenapi.scaffold import doctor_results, initialise, iter_env_lines

    output = args.config if args.config != DEFAULT_CONFIG else Path(args.dir) / DEFAULT_CONFIG
    try:
        result = initialise(args.dir, output, force=args.force)
    except GreenapiError as error:
        print(error.describe(), file=sys.stderr)
        return error.exit_code
    results = doctor_results(result.path)
    if args.json:
        status, code = overall(results)
        print(json.dumps({
            "config": str(result.path),
            "findings": result.findings,
            "notes": result.detection.notes,
            "environment": dict(sorted(result.environment.items())),
            "doctor": {"status": status, "exit_code": code, "checks": [item.to_json() for item in results]},
        }, indent=2, ensure_ascii=False))
        return 0
    print(f"Wrote {result.path}")
    for finding in result.findings:
        print(f"  found: {finding}")
    for note in result.detection.notes:
        print(f"  note: {note}")
    if result.environment:
        start = (result.config.get("target") or {}).get("start") or {}
        if start.get("command"):
            print("greenapi sets these variables when it starts your API; set them yourself if you start it:")
        else:
            print("Start your API with these variables, then run greenapi:")
        for shell, lines in iter_env_lines(result.environment):
            print(f"  {shell}:")
            for line in lines:
                print(f"    {line}")
    print("Checks (greenapi doctor):")
    print(render(results))
    print("Next: review the TODO comments, then run 'greenapi run'.")
    return 0


def _source_root() -> Path | None:
    from greenapi.season1 import Season1NotFoundError, season1_root

    try:
        return season1_root()
    except Season1NotFoundError:
        return None


def _fallback_folder() -> Path | None:
    root = _source_root()
    folder = root / "samples" / "journey-demo" / "fallback" if root is not None else None
    return folder if folder is not None and folder.is_dir() and any(folder.iterdir()) else None


def _prefetch(args: argparse.Namespace) -> int:
    from greenapi.errors import GreenapiError
    from greenapi.observers.containers import ArtefactCache, detect_runtime
    from greenapi.prefetch import bundle_services, export_bundle, import_bundle, prefetch

    config = _optional_config(args)
    preference = config.values["services"].get("runtime", "auto") if config is not None else "auto"
    cache = ArtefactCache()
    services = [] if args.skip_images else None
    runtime = None if args.skip_images else detect_runtime(preference)
    try:
        if args.import_file:
            outcome = import_bundle(cache, runtime, args.import_file)
            restored = outcome["restored"]
            for service, alias in restored["images"].items():
                print(f"Image {service}: restored as {alias} (image ID checked)")
            if restored["agent"]:
                print(f"Java agent: {restored['agent']} (checksum checked)")
            if restored["wheels"]:
                print(f"Wheels: {len(restored['wheels'])} restored")
            for name in restored["files"]:
                print(f"Files: {name} restored under {cache.root / 'files'}")
            print(f"Bundle imported into {cache.root}")
            return 0
        if args.export:
            include = list(args.include)
            fallback = _fallback_folder()
            if fallback is not None and fallback not in include:
                include.append(fallback)
            manifest = export_bundle(cache, runtime, args.export, services=services, include=include)
            for entry in manifest["entries"]:
                print(f"{entry['file']}  {entry['size']} bytes  sha256 {entry['sha256']}")
            print(f"Offline bundle written: {args.export}")
            return 0
        root = _source_root()
        source = root if root is not None and (root / "pyproject.toml").is_file() else None
        result = prefetch(cache, runtime, services=services, wheels=not args.skip_wheels, wheel_source=source)
    except GreenapiError as error:
        print(error.describe(), file=sys.stderr)
        return error.exit_code
    for service, reference in result.images.items():
        print(f"Image {service}: {reference}")
    if args.skip_images:
        print(f"Images skipped ({', '.join(bundle_services(cache.versions))})")
    if result.agent:
        print(f"Java agent: {result.agent} (checksum checked)")
    for wheel in result.wheels:
        print(f"Wheel: {wheel.name}")
    for problem in result.problems:
        print(f"Warning: {problem}", file=sys.stderr)
    print(f"Cache ready: {cache.root}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    args.set_values = [*args.set_values, *getattr(args, "set_values_after", [])]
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
    if args.command == "report":
        return _report(args)
    if args.command == "compare":
        return _compare(args)
    if args.command == "serve":
        return _serve(args)
    if args.command == "prefetch":
        return _prefetch(args)
    if args.command == "init":
        return _init(args)
    if args.command == "demo":
        return _demo(args)
    if args.command == "lab":
        return _lab(args)
    if args.command in ("doctor", "clean"):
        config = _read_config(args)
        if config is None:
            return EXIT_INVALID_INPUT
        return _doctor(args, config) if args.command == "doctor" else _clean(args, config)
    print(f"Command {args.command!r} is not implemented in this release.", file=sys.stderr)
    return 6
