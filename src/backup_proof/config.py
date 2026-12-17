"""TOML configuration loading and validation for backup-proof.

Config file layout (all keys optional, top-level table)::

    restic_bin = "restic"
    restic_args = ["--no-lock"]
    host = "backup-host"
    tags = ["daily"]
    required_paths = ["/etc/ssh/sshd_config"]
    watch_mtime_paths = ["/etc/passwd"]
    max_age_seconds = 108000
    last_ok_file = "/var/lib/backup-proof/last_ok"
    max_skew_seconds = 300
    timeout_seconds = 120
    healthchecks_url = "https://hc-ping.example.invalid/token"
    metric_prefix = "backup_proof"
"""

from __future__ import annotations

import posixpath
import re
import tomllib
import urllib.parse
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

METRIC_PREFIX_RE = re.compile(r"\A[a-zA-Z_:][a-zA-Z0-9_:]*\Z")


class ConfigError(ValueError):
    """Raised when the TOML configuration file is unreadable or invalid."""


@dataclass(frozen=True)
class ProofConfig:
    restic_bin: str = "restic"
    restic_args: tuple[str, ...] = ()
    host: str | None = None
    tags: tuple[str, ...] = ()
    required_paths: tuple[str, ...] = ()
    watch_mtime_paths: tuple[str, ...] = ()
    max_age_seconds: int = 108000
    last_ok_file: Path | None = None
    max_skew_seconds: int = 300
    timeout_seconds: int = 120
    healthchecks_url: str | None = None
    metric_prefix: str = "backup_proof"


def _as_str_tuple(value: Any, name: str) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ConfigError(f"{name}: expected an array of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ConfigError(f"{name}: every entry must be a string")
        out.append(item)
    return tuple(out)


def _as_int(value: Any, name: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{name}: expected an integer")
    if value < minimum:
        raise ConfigError(f"{name}: expected >= {minimum}, got {value}")
    return value


def _normalize_abs_posix(p: str) -> str:
    """Normalize an absolute POSIX path, collapsing leading ``//`` to ``/``."""
    norm = posixpath.normpath(p)
    if norm.startswith("//"):
        norm = "/" + norm.lstrip("/")
    return norm


def _validated_required_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    """Validate required paths: non-empty, absolute, no '..' segments, no duplicates.

    Duplicates are detected after POSIX normalization; the normalized form is stored.
    """
    seen: dict[str, str] = {}
    for p in paths:
        if not p:
            raise ConfigError("required_paths: empty path is not allowed")
        if not p.startswith("/"):
            raise ConfigError(f"required_paths: path must be absolute: {p!r}")
        if ".." in p.split("/"):
            raise ConfigError(f"required_paths: '..' segments are not allowed: {p!r}")
        normalized = _normalize_abs_posix(p)
        if normalized in seen:
            raise ConfigError(f"required_paths: duplicate path after normalization: {normalized!r}")
        seen[normalized] = p
    return tuple(seen)


def _validated_watch_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    """Validate watch paths: non-empty and absolute; stored normalized."""
    out: list[str] = []
    for p in paths:
        if not p:
            raise ConfigError("watch_mtime_paths: empty path is not allowed")
        if not p.startswith("/"):
            raise ConfigError(f"watch_mtime_paths: path must be absolute: {p!r}")
        if ".." in p.split("/"):
            raise ConfigError(f"watch_mtime_paths: '..' segments are not allowed: {p!r}")
        out.append(_normalize_abs_posix(p))
    return tuple(out)


def validate_healthchecks_url(url: str, *, source: str = "healthchecks_url") -> str:
    """Validate an http(s) URL with a non-empty host, without echoing secrets on error."""
    cleaned = url.strip()
    parts = urllib.parse.urlsplit(cleaned)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(f"{source}: expected a valid http(s) URL with a host")
    return cleaned


def load_config(path: Path) -> ProofConfig:
    """Load and validate a TOML config file into a :class:`ProofConfig`."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"cannot read config file {path}: {exc}") from exc
    try:
        data: dict[str, Any] = tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ConfigError(f"config file {path} is not valid UTF-8: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc

    known = {f.name for f in fields(ProofConfig)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(f"unknown config keys: {', '.join(unknown)}")

    kwargs: dict[str, Any] = {}

    if "restic_bin" in data:
        restic_bin = data["restic_bin"]
        if not isinstance(restic_bin, str) or not restic_bin.strip():
            raise ConfigError("restic_bin: expected a non-empty string")
        kwargs["restic_bin"] = restic_bin

    if "restic_args" in data:
        restic_args = _as_str_tuple(data["restic_args"], "restic_args")
        for arg in restic_args:
            if not arg.startswith("-"):
                raise ConfigError("restic_args: every entry must be a flag starting with '-'")
        kwargs["restic_args"] = restic_args

    if "host" in data:
        host = data["host"]
        if not isinstance(host, str) or not host.strip():
            raise ConfigError("host: expected a non-empty string")
        kwargs["host"] = host

    if "tags" in data:
        tags = _as_str_tuple(data["tags"], "tags")
        for tag in tags:
            if not tag.strip():
                raise ConfigError("tags: every entry must be a non-empty string")
            if "," in tag:
                raise ConfigError("tags: commas are not allowed (restic treats --tag a,b as AND)")
        kwargs["tags"] = tags

    if "required_paths" in data:
        kwargs["required_paths"] = _validated_required_paths(_as_str_tuple(data["required_paths"], "required_paths"))

    if "watch_mtime_paths" in data:
        kwargs["watch_mtime_paths"] = _validated_watch_paths(
            _as_str_tuple(data["watch_mtime_paths"], "watch_mtime_paths")
        )

    if "max_age_seconds" in data:
        kwargs["max_age_seconds"] = _as_int(data["max_age_seconds"], "max_age_seconds", minimum=1)

    if "last_ok_file" in data:
        last_ok_file = data["last_ok_file"]
        if not isinstance(last_ok_file, str) or not last_ok_file.strip():
            raise ConfigError("last_ok_file: expected a non-empty string")
        if not last_ok_file.startswith("/"):
            raise ConfigError(f"last_ok_file: path must be absolute: {last_ok_file!r}")
        kwargs["last_ok_file"] = Path(_normalize_abs_posix(last_ok_file))

    if "max_skew_seconds" in data:
        kwargs["max_skew_seconds"] = _as_int(data["max_skew_seconds"], "max_skew_seconds", minimum=0)

    if "timeout_seconds" in data:
        kwargs["timeout_seconds"] = _as_int(data["timeout_seconds"], "timeout_seconds", minimum=1)

    if "healthchecks_url" in data:
        url = data["healthchecks_url"]
        if not isinstance(url, str):
            raise ConfigError("healthchecks_url: expected an http(s) URL string")
        kwargs["healthchecks_url"] = validate_healthchecks_url(url, source="healthchecks_url")

    if "metric_prefix" in data:
        prefix = data["metric_prefix"]
        if not isinstance(prefix, str) or not METRIC_PREFIX_RE.fullmatch(prefix):
            raise ConfigError("metric_prefix: must match ^[a-zA-Z_:][a-zA-Z0-9_:]*$")
        kwargs["metric_prefix"] = prefix

    return ProofConfig(**kwargs)
