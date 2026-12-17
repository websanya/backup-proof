"""Command line interface for backup-proof.

Exit codes:
  0 - the proof passed (result.ok)
  1 - the proof failed
  2 - config or argument error (including unwritable output paths)

A failing healthchecks ping is reported as a warning on stderr and never
changes the exit code or blocks --output/--textfile writes.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import replace
from pathlib import Path

from . import __version__
from .checker import ProofResult, check_backup
from .config import ConfigError, load_config, validate_healthchecks_url
from .notify import NotifyError, send_healthchecks_ping
from .render import atomic_write, render_json, render_prom

EXIT_OK = 0
EXIT_PROOF_FAILED = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backup-proof",
        description=(
            "Prove a restic backup is fresh, complete and consistent: fresh "
            "snapshot, required files present inside it, watched local files "
            "not modified after the snapshot."
        ),
    )
    parser.add_argument(
        "--config",
        required=True,
        metavar="PATH",
        help="path to the TOML config file",
    )
    parser.add_argument(
        "--format",
        choices=("json", "prom"),
        default="json",
        help="output format (default: json)",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="render JSON as a single line",
    )
    parser.add_argument(
        "--output",
        metavar="PATH",
        help="atomically write the rendered result to PATH (mode 0640; default: stdout)",
    )
    parser.add_argument(
        "--textfile",
        metavar="PATH",
        help=(
            "atomically write Prometheus metrics for the node_exporter "
            "textfile collector (mode 0644, always prom, independent of --format)"
        ),
    )
    parser.add_argument(
        "--healthchecks-url",
        metavar="URL",
        help="override the healthchecks ping URL from the config (prefer config file with 0640 permissions)",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="do not send a healthchecks ping even if a URL is configured",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"backup-proof {__version__}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(Path(args.config))
    except ConfigError as exc:
        print(f"backup-proof: config error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.healthchecks_url is not None:
        try:
            url = validate_healthchecks_url(args.healthchecks_url, source="--healthchecks-url")
        except ConfigError as exc:
            print(f"backup-proof: {exc}", file=sys.stderr)
            return EXIT_USAGE
        config = replace(config, healthchecks_url=url)

    try:
        result = check_backup(config)
    except Exception as exc:
        result = ProofResult(
            ok=False,
            status="error",
            checked_at=int(time.time()),
            error=f"unexpected error: {type(exc).__name__}: {exc}",
        )

    write_failed = False

    # Write --textfile first and independently so monitoring never sees a stale ok=1.
    if args.textfile:
        try:
            atomic_write(
                Path(args.textfile),
                render_prom(result, prefix=config.metric_prefix),
                mode=0o644,
            )
        except OSError as exc:
            print(f"backup-proof: cannot write textfile: {exc}", file=sys.stderr)
            write_failed = True

    if args.format == "prom":
        content = render_prom(result, prefix=config.metric_prefix)
    else:
        content = render_json(result, compact=args.compact)

    try:
        if args.output:
            atomic_write(Path(args.output), content, mode=0o640)
        else:
            sys.stdout.write(content)
    except OSError as exc:
        print(f"backup-proof: cannot write output: {exc}", file=sys.stderr)
        write_failed = True

    if not args.no_notify and config.healthchecks_url is not None:
        try:
            send_healthchecks_ping(config.healthchecks_url, result.ok)
        except NotifyError as exc:
            print(f"backup-proof: healthchecks ping failed: {exc}", file=sys.stderr)

    if write_failed:
        return EXIT_USAGE
    return EXIT_OK if result.ok else EXIT_PROOF_FAILED
