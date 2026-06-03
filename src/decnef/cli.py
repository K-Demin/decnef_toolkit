from __future__ import annotations

import argparse
from pathlib import Path

from decnef.config import ConfigError, load_config, template_config_text
from decnef.external import check_external_tools, check_python_packages, format_checks
from decnef.io import check_configured_data, format_data_checks
from decnef.pipeline_steps import format_steps
from decnef.preproc import run_preproc
from decnef.realtime import run_realtime


def _add_config_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", required=True, type=Path, help="Path to DecNef YAML config.")


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.path)
    target.mkdir(parents=True, exist_ok=True)
    config_path = target / "decnef_config.yml"
    if config_path.exists() and not args.force:
        print(f"Config already exists: {config_path}")
        print("Use --force to overwrite.")
        return 1
    config_path.write_text(template_config_text(), encoding="utf-8")
    print(f"Created {config_path}")
    return 0


def cmd_check_env(args: argparse.Namespace) -> int:
    checks = check_python_packages()
    checks.extend(check_external_tools(scope=args.scope))
    print(format_checks(checks))
    return 0 if all(check.ok for check in checks) else 2


def cmd_check_data(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    checks = check_configured_data(cfg)
    print(format_data_checks(checks))
    return 0 if all(check.ok or not check.required for check in checks) else 2


def cmd_inspect(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    print(f"subject: {cfg.subject}")
    print(f"session: {cfg.session}")
    print(f"output:  {cfg.subject_session_dir}")
    print(f"RT ref:  {cfg.rt_ref_epi}")
    print(f"fieldmap:{cfg.pyhysco_fieldmap}")
    print()
    print("Offline pipeline:")
    print(format_steps(run_preproc(cfg, dry_run=True)))
    print()
    print("Realtime pipeline:")
    print(format_steps(run_realtime(cfg, dry_run=True)))
    return 0


def cmd_preproc(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    steps = run_preproc(cfg, dry_run=not args.execute)
    print(format_steps(steps))
    if not args.execute:
        print("\nDry run only. Execution adapters are not enabled in this scaffold.")
    return 0


def cmd_rt(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    steps = run_realtime(cfg, dry_run=not args.execute)
    print(format_steps(steps))
    if not args.execute:
        print("\nDry run only. Execution adapters are not enabled in this scaffold.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="decnef", description="DecNef realtime fMRI toolkit")
    sub = parser.add_subparsers(dest="cmd", required=True)

    init_p = sub.add_parser("init", help="Create a starter config.")
    init_p.add_argument("path", nargs="?", default=".", help="Folder where config should be created.")
    init_p.add_argument("--force", action="store_true", help="Overwrite existing config.")
    init_p.set_defaults(func=cmd_init)

    env_p = sub.add_parser("check-env", help="Check Python packages and external tools.")
    env_p.add_argument(
        "--scope",
        choices=["preproc", "realtime"],
        default=None,
        help="Only check tools needed for one scope.",
    )
    env_p.set_defaults(func=cmd_check_env)

    data_p = sub.add_parser("check-data", help="Check files referenced by config.")
    _add_config_arg(data_p)
    data_p.set_defaults(func=cmd_check_data)

    inspect_p = sub.add_parser("inspect", help="Print resolved paths and pipeline steps.")
    _add_config_arg(inspect_p)
    inspect_p.set_defaults(func=cmd_inspect)

    preproc_p = sub.add_parser("preproc", help="Run or print offline preprocessing plan.")
    _add_config_arg(preproc_p)
    preproc_p.add_argument("--execute", action="store_true", help="Run execution adapters.")
    preproc_p.set_defaults(func=cmd_preproc)

    rt_p = sub.add_parser("rt", help="Run or print realtime processing plan.")
    _add_config_arg(rt_p)
    rt_p.add_argument("--execute", action="store_true", help="Run execution adapters.")
    rt_p.set_defaults(func=cmd_rt)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 2
