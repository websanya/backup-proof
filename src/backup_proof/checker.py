"""Core proof logic: query restic, verify freshness, contents and local mtimes.

The proof has five steps:

1. Pick the freshest snapshot from ``restic snapshots --json`` (the array
   order is never trusted).
2. Verify the snapshot timestamp is not in the future beyond ``max_skew_seconds``
   and that its age does not exceed ``max_age_seconds``.
3. Optionally cross-check the snapshot time against ``last_ok_file``'s mtime
   (``max_skew_seconds`` window).
4. Verify every ``required_paths`` entry exists as a ``type == "file"`` record
   inside the snapshot (``restic ls --json <id> -- <paths...>``).
5. Verify no ``watch_mtime_paths`` file was modified after the snapshot.

Status priority when multiple problems are found:
``error`` > ``no_snapshot`` > ``stale`` > ``missing_paths`` > ``config_newer``
> ``ok``. All diagnostic fields are filled regardless of the winning status,
so the operator sees the full picture at once.

A missing file in ``watch_mtime_paths`` is treated as a hard ``error``: the
proof cannot certify consistency when a watched file cannot be stat'ed.
"""

from __future__ import annotations

import datetime
import json
import os
import posixpath
import re
import subprocess  # nosec B404
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .config import ProofConfig

STATUS_VALUES = ("ok", "stale", "missing_paths", "config_newer", "no_snapshot", "error")

_RestRunner = Callable[[ProofConfig, list[str]], str]

_TS_RE = re.compile(
    r"\A(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})"
    r"(?:\.(\d+))?"
    r"(Z|z|[+-]\d{2}:?\d{2})?\Z"
)

_URL_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^/\s@]+)@")
_SFTP_USERINFO_RE = re.compile(r"\b(sftp:)([^/\s@:]+)@")


class ResticError(RuntimeError):
    """A restic invocation failed, timed out, or produced unparseable output."""


@dataclass(frozen=True, kw_only=True)
class ProofResult:
    """Machine-readable outcome of a single backup proof run.

    ``checked_at`` and ``snapshot_at`` are both Unix timestamps in seconds.
    """

    schema_version: int = 1
    ok: bool
    status: str
    checked_at: int
    snapshot_id: str | None = None
    snapshot_at: int | None = None
    age_seconds: int | None = None
    required_total: int = 0
    required_found: int = 0
    missing_paths: tuple[str, ...] = ()
    config_newer_paths: tuple[str, ...] = ()
    last_ok_skew_seconds: int | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "ok": self.ok,
            "status": self.status,
            "checked_at": self.checked_at,
            "snapshot_id": self.snapshot_id,
            "snapshot_at": self.snapshot_at,
            "age_seconds": self.age_seconds,
            "required_total": self.required_total,
            "required_found": self.required_found,
            "missing_paths": list(self.missing_paths),
            "config_newer_paths": list(self.config_newer_paths),
            "last_ok_skew_seconds": self.last_ok_skew_seconds,
            "error": self.error,
        }


def _sanitize_stderr(text: str | None, limit: int = 400) -> str:
    """Flatten, redact credentials/repository URLs, and truncate stderr."""
    if not text:
        return ""
    flat = " ".join(text.split())
    repo_env = os.environ.get("RESTIC_REPOSITORY", "").strip()
    if repo_env and repo_env in flat:
        flat = flat.replace(repo_env, "<redacted-repo>")
    flat = _URL_USERINFO_RE.sub(r"\1<redacted>@", flat)
    flat = _SFTP_USERINFO_RE.sub(r"\1<redacted>@", flat)
    if len(flat) > limit:
        flat = flat[: limit - 3] + "..."
    return flat


def _now_ns() -> int:
    return time.time_ns()


def run_restic(config: ProofConfig, subargs: Sequence[str]) -> str:
    """Run restic with a strict argv list (no shell) and return stdout.

    Raises :class:`ResticError` on a missing binary, OS exec failure, timeout,
    or non-zero exit. stderr is sanitized and redacted before being embedded.
    """
    argv = [config.restic_bin, *config.restic_args, *subargs]
    try:
        proc = subprocess.run(  # nosec B603
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=config.timeout_seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ResticError(f"restic binary not found: {config.restic_bin!r}") from exc
    except PermissionError as exc:
        raise ResticError(f"restic binary not executable: {config.restic_bin!r}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ResticError(f"restic timed out after {config.timeout_seconds}s") from exc
    except OSError as exc:
        raise ResticError(f"failed to execute restic: {exc}") from exc
    if proc.returncode != 0:
        detail = _sanitize_stderr(proc.stderr)
        suffix = f": {detail}" if detail else ""
        raise ResticError(f"restic {' '.join(subargs)} exited with code {proc.returncode}{suffix}")
    return proc.stdout


def parse_iso_timestamp_ns(ts: str) -> int:
    """Parse an ISO-8601 timestamp (restic style) into Unix nanoseconds.

    Supports optional fractional seconds down to nanosecond precision
    (longer fractions are truncated), a trailing ``Z``/``z`` or a
    ``+HH:MM``/``-HH:MM``/``+HHMM`` offset. A timestamp without an offset is
    interpreted as UTC. Raises :class:`ValueError` on malformed input.
    """
    text = ts.strip()
    match = _TS_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"invalid ISO-8601 timestamp: {ts!r}")
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    frac = match.group(7) or ""
    offset = match.group(8) or "Z"
    try:
        dt = datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.UTC)
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 timestamp: {ts!r}") from exc
    epoch_s = int(dt.timestamp())
    if len(frac) > 9:
        frac = frac[:9]
    frac_ns = int(frac.ljust(9, "0")) if frac else 0
    if offset in ("Z", "z"):
        offset_s = 0
    else:
        sign = -1 if offset[0] == "-" else 1
        digits = offset[1:].replace(":", "")
        off_h = int(digits[:2])
        off_m = int(digits[2:4])
        if off_h > 23 or off_m > 59:
            raise ValueError(f"invalid timezone offset in timestamp: {ts!r}")
        offset_s = sign * (off_h * 3600 + off_m * 60)
    return (epoch_s - offset_s) * 1_000_000_000 + frac_ns


def _normalize_snapshot_path(p: str) -> str:
    """Normalize a path for comparison: restic stores paths relative to the
    snapshot root (no leading slash), config uses absolute paths."""
    p = p.strip()
    if not p.startswith("/"):
        p = "/" + p
    norm = posixpath.normpath(p)
    if norm.startswith("//"):
        norm = "/" + norm.lstrip("/")
    return norm


def _parse_snapshots(stdout: str) -> list[tuple[int, str]]:
    """Parse ``restic snapshots --json`` into ``(time_ns, id)``, newest first."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ResticError(f"invalid JSON from 'restic snapshots': {exc}") from exc
    if not isinstance(data, list):
        raise ResticError("'restic snapshots' did not return a JSON array")
    parsed: list[tuple[int, str]] = []
    for item in data:
        if not isinstance(item, dict):
            raise ResticError("'restic snapshots' returned a non-object entry")
        snap_id = item.get("id")
        time_s = item.get("time")
        if not isinstance(snap_id, str) or not isinstance(time_s, str):
            raise ResticError("'restic snapshots' entry is missing 'id' or 'time'")
        try:
            time_ns = parse_iso_timestamp_ns(time_s)
        except ValueError as exc:
            raise ResticError(f"snapshot {snap_id!r} has bad timestamp {time_s!r}: {exc}") from exc
        parsed.append((time_ns, snap_id))
    parsed.sort(key=lambda item: item[0], reverse=True)
    return parsed


def _parse_ls_ndjson(stdout: str) -> set[str]:
    """Parse ``restic ls --json`` NDJSON into the set of file paths (normalized).

    Only records with ``type == "file"`` and a non-empty ``path`` field count.
    """
    found: set[str] = set()
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ResticError(f"invalid NDJSON from 'restic ls': {exc}") from exc
        if not isinstance(entry, dict):
            raise ResticError("'restic ls' returned a non-object NDJSON entry")
        if entry.get("type") == "file":
            path = entry.get("path")
            if isinstance(path, str) and path:
                found.add(_normalize_snapshot_path(path))
    return found


def check_backup(
    config: ProofConfig,
    now_ns: int | None = None,
    runner: _RestRunner | None = None,
) -> ProofResult:
    """Run the full backup proof and return a :class:`ProofResult`.

    ``now_ns`` pins "now" in Unix nanoseconds (tests). ``runner`` replaces the
    restic invocation with a callable ``(config, subargs) -> stdout`` and
    exists so unit tests can feed canned restic output without a repository.
    """
    run = runner if runner is not None else run_restic
    now = now_ns if now_ns is not None else _now_ns()
    checked_at = now // 1_000_000_000

    # Step 1: find the freshest snapshot (never trust the array order).
    snap_subargs: list[str] = ["snapshots"]
    for tag in config.tags:
        snap_subargs += ["--tag", tag]
    if config.host:
        snap_subargs += ["--host", config.host]
    snap_subargs.append("--json")

    try:
        snapshots = _parse_snapshots(run(config, snap_subargs))
    except ResticError as exc:
        return ProofResult(ok=False, status="error", checked_at=checked_at, error=str(exc))

    if not snapshots:
        return ProofResult(
            ok=False,
            status="no_snapshot",
            checked_at=checked_at,
            error="no snapshots found in the repository",
        )

    snapshot_at_ns, snapshot_id = snapshots[0]
    snapshot_s = snapshot_at_ns // 1_000_000_000

    # Step 2: snapshot age and future-timestamp guard.
    hard_errors: list[str] = []
    stale_reasons: list[str] = []
    future_skew_ns = snapshot_at_ns - now
    if future_skew_ns > config.max_skew_seconds * 1_000_000_000:
        future_s = future_skew_ns // 1_000_000_000
        hard_errors.append(
            f"snapshot timestamp is {future_s}s in the future (max_skew_seconds={config.max_skew_seconds})"
        )
    age_seconds = max(0, (now - snapshot_at_ns) // 1_000_000_000)
    if age_seconds > config.max_age_seconds:
        stale_reasons.append(f"snapshot age {age_seconds}s exceeds max_age_seconds={config.max_age_seconds}")

    # Step 3: optional cross-check against the last-ok marker file.
    last_ok_skew_seconds: int | None = None
    if config.last_ok_file is not None:
        try:
            last_ok_stat = os.stat(config.last_ok_file)
        except OSError:
            stale_reasons.append(f"last_ok_file not found: {config.last_ok_file}")
        else:
            last_ok_s = last_ok_stat.st_mtime_ns // 1_000_000_000
            last_ok_skew_seconds = abs(last_ok_s - snapshot_s)
            if last_ok_skew_seconds > config.max_skew_seconds:
                stale_reasons.append(
                    f"last_ok_file mtime differs from snapshot by {last_ok_skew_seconds}s "
                    f"(max_skew_seconds={config.max_skew_seconds})"
                )

    # Step 4: required paths must exist as files inside the snapshot.
    missing_paths: list[str] = []
    required_total = len(config.required_paths)
    required_found = 0
    if required_total:
        ls_subargs = ["ls", "--json", snapshot_id, "--", *config.required_paths]
        try:
            ls_stdout = run(config, ls_subargs)
        except ResticError as exc:
            hard_errors.append(str(exc))
        else:
            try:
                found = _parse_ls_ndjson(ls_stdout)
            except ResticError as exc:
                hard_errors.append(str(exc))
            else:
                for required in config.required_paths:
                    if _normalize_snapshot_path(required) in found:
                        required_found += 1
                    else:
                        missing_paths.append(required)

    # Step 5: watched local files must not be modified after the snapshot.
    config_newer_paths: list[str] = []
    for watch_path in config.watch_mtime_paths:
        try:
            watch_stat = os.stat(watch_path)
        except OSError:
            hard_errors.append(f"watch_mtime_path not found: {watch_path}")
            continue
        if watch_stat.st_mtime_ns > snapshot_at_ns:
            config_newer_paths.append(watch_path)

    # Status priority: error > no_snapshot > stale > missing_paths > config_newer > ok.
    if hard_errors:
        status = "error"
        error = "; ".join([*hard_errors, *stale_reasons])
    elif stale_reasons:
        status = "stale"
        error = "; ".join(stale_reasons)
    elif missing_paths:
        status = "missing_paths"
        error = None
    elif config_newer_paths:
        status = "config_newer"
        error = None
    else:
        status = "ok"
        error = None

    return ProofResult(
        ok=status == "ok",
        status=status,
        checked_at=checked_at,
        snapshot_id=snapshot_id,
        snapshot_at=snapshot_s,
        age_seconds=age_seconds,
        required_total=required_total,
        required_found=required_found,
        missing_paths=tuple(missing_paths),
        config_newer_paths=tuple(config_newer_paths),
        last_ok_skew_seconds=last_ok_skew_seconds,
        error=error,
    )
