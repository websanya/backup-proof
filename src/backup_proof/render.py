"""Output rendering: JSON, Prometheus exposition format, atomic file writes."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path

from . import __version__
from .checker import STATUS_VALUES, ProofResult


def render_json(result: ProofResult, compact: bool = False) -> str:
    """Render a :class:`ProofResult` as JSON (pretty-printed by default)."""
    data = result.to_dict()
    if compact:
        return json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n"
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def escape_prom_label(value: str) -> str:
    """Escape a string for use inside a double-quoted Prometheus label value.

    Prometheus text format allows ``\\``, ``\"``, and ``\n`` escapes. Carriage
    returns are stripped so label values never break line-oriented parsers.
    """
    return value.replace("\r", "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render_prom(result: ProofResult, prefix: str = "backup_proof") -> str:
    """Render a :class:`ProofResult` in the Prometheus text exposition format.

    Every metric family gets ``# HELP`` and ``# TYPE gauge`` headers; the
    status family carries one sample per :data:`STATUS_VALUES` with 1 for the
    current state and 0 for the rest. The output ends with a single newline.
    """
    lines: list[str] = [
        f"# HELP {prefix}_ok Whether the backup proof passed (1) or failed (0).",
        f"# TYPE {prefix}_ok gauge",
        f"{prefix}_ok {1 if result.ok else 0}",
        f"# HELP {prefix}_checked_timestamp_seconds Unix time of the check.",
        f"# TYPE {prefix}_checked_timestamp_seconds gauge",
        f"{prefix}_checked_timestamp_seconds {result.checked_at}",
    ]
    if result.snapshot_at is not None:
        lines += [
            f"# HELP {prefix}_snapshot_timestamp_seconds Unix time of the freshest snapshot.",
            f"# TYPE {prefix}_snapshot_timestamp_seconds gauge",
            f"{prefix}_snapshot_timestamp_seconds {result.snapshot_at}",
        ]
    if result.age_seconds is not None:
        lines += [
            f"# HELP {prefix}_snapshot_age_seconds Age of the freshest snapshot in seconds.",
            f"# TYPE {prefix}_snapshot_age_seconds gauge",
            f"{prefix}_snapshot_age_seconds {result.age_seconds}",
        ]
    lines += [
        f"# HELP {prefix}_required_paths_count Number of required paths checked in the snapshot.",
        f"# TYPE {prefix}_required_paths_count gauge",
        f"{prefix}_required_paths_count {result.required_total}",
        f"# HELP {prefix}_required_paths_found Number of required paths found in the snapshot.",
        f"# TYPE {prefix}_required_paths_found gauge",
        f"{prefix}_required_paths_found {result.required_found}",
        f"# HELP {prefix}_config_newer_paths_count Number of watched local paths modified after the snapshot.",
        f"# TYPE {prefix}_config_newer_paths_count gauge",
        f"{prefix}_config_newer_paths_count {len(result.config_newer_paths)}",
        f"# HELP {prefix}_status Backup proof status (1 for the current state, 0 for the rest).",
        f"# TYPE {prefix}_status gauge",
    ]
    for state in STATUS_VALUES:
        lines.append(f'{prefix}_status{{state="{state}"}} {1 if result.status == state else 0}')
    lines += [
        f"# HELP {prefix}_info Constant metric carrying backup-proof version metadata.",
        f"# TYPE {prefix}_info gauge",
        f'{prefix}_info{{version="{escape_prom_label(__version__)}"}} 1',
    ]
    return "\n".join(lines) + "\n"


def atomic_write(path: Path, content: str, mode: int = 0o644) -> None:
    """Write ``content`` to ``path`` atomically with the given file mode.

    Writes to a temporary file in the target directory, fsyncs it, applies
    ``mode`` via ``os.fchmod`` (umask-independent), renames it over the target
    with ``os.replace``, and fsyncs the parent directory when supported. On any
    failure the temporary file is removed.
    """
    path = Path(path)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.fchmod(tmp.fileno(), mode)
        os.replace(tmp_path, path)
        tmp_path = None
        dir_fd: int | None = None
        try:
            dir_fd = os.open(path.parent, os.O_RDONLY)
            os.fsync(dir_fd)
        except OSError:
            pass
        finally:
            if dir_fd is not None:
                with contextlib.suppress(OSError):
                    os.close(dir_fd)
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
