"""Tests for backup_proof: config, checker, render, notify and cli."""

from __future__ import annotations

import datetime
import http.server
import json
import os
import stat as stat_module
import threading
import urllib.request
from pathlib import Path

import pytest

from backup_proof import __version__, cli
from backup_proof.checker import (
    STATUS_VALUES,
    ProofResult,
    ResticError,
    check_backup,
    parse_iso_timestamp_ns,
    run_restic,
)
from backup_proof.config import ConfigError, ProofConfig, load_config
from backup_proof.notify import (
    NotifyError,
    _NoRedirectHandler,
    build_ping_url,
    send_healthchecks_ping,
)
from backup_proof.render import atomic_write, escape_prom_label, render_json, render_prom

SNAP_ID = "abc123def456789"
SNAP_TIME = "2026-12-17T03:00:01.123456789Z"
SNAP_NS = parse_iso_timestamp_ns(SNAP_TIME)
NOW_NS = SNAP_NS + 60 * 1_000_000_000  # 60 seconds after the snapshot


def utc_ns(year: int, month: int, day: int, hour: int, minute: int, second: int) -> int:
    dt = datetime.datetime(year, month, day, hour, minute, second, tzinfo=datetime.UTC)
    return int(dt.timestamp()) * 1_000_000_000


def write_config(tmp_path: Path, text: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def snapshots_json(*entries: tuple[str, str]) -> str:
    return json.dumps([{"id": sid, "time": t} for sid, t in entries])


def ls_ndjson(*entries: dict[str, object]) -> str:
    return "\n".join(json.dumps(entry) for entry in entries) + "\n"


class FakeRestic:
    """Stand-in for the restic binary: canned stdout, optional failures."""

    def __init__(
        self,
        snapshots: str = "[]",
        ls: str = "",
        snapshots_error: str | None = None,
        ls_error: str | None = None,
    ) -> None:
        self.snapshots = snapshots
        self.ls = ls
        self.snapshots_error = snapshots_error
        self.ls_error = ls_error
        self.calls: list[list[str]] = []

    def __call__(self, config: ProofConfig, subargs: list[str]) -> str:
        self.calls.append(list(subargs))
        head = subargs[0] if subargs else ""
        if head == "snapshots":
            if self.snapshots_error is not None:
                raise ResticError(self.snapshots_error)
            return self.snapshots
        if head == "ls":
            if self.ls_error is not None:
                raise ResticError(self.ls_error)
            return self.ls
        return ""


def make_result(**overrides: object) -> ProofResult:
    base: dict[str, object] = dict(
        ok=True,
        status="ok",
        checked_at=1765940401,
        snapshot_id=SNAP_ID,
        snapshot_at=SNAP_NS // 1_000_000_000,
        age_seconds=60,
        required_total=2,
        required_found=2,
    )
    base.update(overrides)
    return ProofResult(**base)  # type: ignore[arg-type]


# --------------------------------------------------------------------------
# config: loading and validation
# --------------------------------------------------------------------------


def test_load_config_defaults(tmp_path: Path) -> None:
    cfg = load_config(write_config(tmp_path))
    assert cfg.restic_bin == "restic"
    assert cfg.restic_args == ()
    assert cfg.host is None
    assert cfg.tags == ()
    assert cfg.required_paths == ()
    assert cfg.watch_mtime_paths == ()
    assert cfg.max_age_seconds == 108000
    assert cfg.last_ok_file is None
    assert cfg.max_skew_seconds == 300
    assert cfg.timeout_seconds == 120
    assert cfg.healthchecks_url is None
    assert cfg.metric_prefix == "backup_proof"


def test_load_config_full(tmp_path: Path) -> None:
    text = (
        'restic_bin = "/usr/bin/restic"\n'
        'restic_args = ["--no-lock"]\n'
        'host = "backup-host"\n'
        'tags = ["daily", "important"]\n'
        'required_paths = ["/etc/ssh/sshd_config", "/home/brat/.config/app/settings.toml"]\n'
        'watch_mtime_paths = ["/etc/passwd", "/etc/hosts"]\n'
        "max_age_seconds = 90000\n"
        'last_ok_file = "/var/lib/backup-proof/last_ok"\n'
        "max_skew_seconds = 600\n"
        "timeout_seconds = 30\n"
        'healthchecks_url = "https://hc-ping.example.invalid/token"\n'
        'metric_prefix = "my_backup_proof"\n'
    )
    cfg = load_config(write_config(tmp_path, text))
    assert cfg.restic_bin == "/usr/bin/restic"
    assert cfg.restic_args == ("--no-lock",)
    assert cfg.host == "backup-host"
    assert cfg.tags == ("daily", "important")
    assert cfg.required_paths == ("/etc/ssh/sshd_config", "/home/brat/.config/app/settings.toml")
    assert cfg.watch_mtime_paths == ("/etc/passwd", "/etc/hosts")
    assert cfg.max_age_seconds == 90000
    assert cfg.last_ok_file == Path("/var/lib/backup-proof/last_ok")
    assert cfg.max_skew_seconds == 600
    assert cfg.timeout_seconds == 30
    assert cfg.healthchecks_url == "https://hc-ping.example.invalid/token"
    assert cfg.metric_prefix == "my_backup_proof"


def test_load_config_normalizes_required_paths(tmp_path: Path) -> None:
    cfg = load_config(write_config(tmp_path, 'required_paths = ["/etc/./ssh//sshd_config"]\n'))
    assert cfg.required_paths == ("/etc/ssh/sshd_config",)


def test_load_config_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read config"):
        load_config(tmp_path / "nope.toml")


def test_load_config_invalid_toml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="invalid TOML"):
        load_config(write_config(tmp_path, "restic_bin = "))


def test_load_config_unknown_key(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown config keys"):
        load_config(write_config(tmp_path, "restic_binn = 'x'\n"))


def test_load_config_relative_required_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="absolute"):
        load_config(write_config(tmp_path, 'required_paths = ["etc/passwd"]\n'))


def test_load_config_empty_required_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="empty path"):
        load_config(write_config(tmp_path, 'required_paths = [""]\n'))


def test_load_config_dotdot_required_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"\.\."):
        load_config(write_config(tmp_path, 'required_paths = ["/etc/../etc/passwd"]\n'))


def test_load_config_duplicate_required_paths(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="duplicate"):
        load_config(write_config(tmp_path, 'required_paths = ["/etc/a", "/etc/./a", "/etc//a"]\n'))


def test_load_config_non_string_required_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="required_paths"):
        load_config(write_config(tmp_path, "required_paths = [1, 2]\n"))


def test_load_config_relative_watch_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="watch_mtime_paths"):
        load_config(write_config(tmp_path, 'watch_mtime_paths = ["relative/file"]\n'))


def test_load_config_bad_metric_prefix(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="metric_prefix"):
        load_config(write_config(tmp_path, 'metric_prefix = "9bad"\n'))
    with pytest.raises(ConfigError, match="metric_prefix"):
        load_config(write_config(tmp_path, 'metric_prefix = "has-dash"\n'))


def test_load_config_bad_healthchecks_url(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="healthchecks_url"):
        load_config(write_config(tmp_path, 'healthchecks_url = "ftp://hc-ping.example.invalid/x"\n'))


def test_load_config_healthchecks_url_empty_string_ok(tmp_path: Path) -> None:
    # An empty string is not a valid URL, but null/omitted simply stays None.
    cfg = load_config(write_config(tmp_path))
    assert cfg.healthchecks_url is None


def test_load_config_max_age_zero(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="max_age_seconds"):
        load_config(write_config(tmp_path, "max_age_seconds = 0\n"))


def test_load_config_negative_skew(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="max_skew_seconds"):
        load_config(write_config(tmp_path, "max_skew_seconds = -5\n"))


def test_load_config_zero_timeout(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="timeout_seconds"):
        load_config(write_config(tmp_path, "timeout_seconds = 0\n"))


def test_load_config_bool_as_int(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="max_age_seconds"):
        load_config(write_config(tmp_path, "max_age_seconds = true\n"))


def test_load_config_empty_restic_bin(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="restic_bin"):
        load_config(write_config(tmp_path, 'restic_bin = ""\n'))


# --------------------------------------------------------------------------
# parse_iso_timestamp_ns
# --------------------------------------------------------------------------


def test_parse_iso_ns_nanoseconds_z() -> None:
    assert parse_iso_timestamp_ns("2026-12-17T03:00:01.123456789Z") == (utc_ns(2026, 12, 17, 3, 0, 1) + 123_456_789)


def test_parse_iso_ns_no_fraction() -> None:
    assert parse_iso_timestamp_ns("2026-12-17T03:00:01Z") == utc_ns(2026, 12, 17, 3, 0, 1)


def test_parse_iso_ns_positive_offset() -> None:
    # 06:00:01+03:00 is 03:00:01 UTC
    assert parse_iso_timestamp_ns("2026-12-17T06:00:01+03:00") == utc_ns(2026, 12, 17, 3, 0, 1)


def test_parse_iso_ns_negative_offset() -> None:
    # 00:00:01-03:00 is 03:00:01 UTC
    assert parse_iso_timestamp_ns("2026-12-17T00:00:01-03:00") == utc_ns(2026, 12, 17, 3, 0, 1)


def test_parse_iso_ns_offset_without_colon() -> None:
    assert parse_iso_timestamp_ns("2026-12-17T06:00:01+0300") == utc_ns(2026, 12, 17, 3, 0, 1)


def test_parse_iso_ns_naive_is_utc() -> None:
    assert parse_iso_timestamp_ns("2026-12-17T03:00:01") == utc_ns(2026, 12, 17, 3, 0, 1)


def test_parse_iso_ns_short_fraction() -> None:
    assert parse_iso_timestamp_ns("2026-12-17T03:00:01.5Z") == utc_ns(2026, 12, 17, 3, 0, 1) + 500_000_000


def test_parse_iso_ns_long_fraction_truncated() -> None:
    assert parse_iso_timestamp_ns("2026-12-17T03:00:01.1234567891Z") == (utc_ns(2026, 12, 17, 3, 0, 1) + 123_456_789)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not-a-timestamp",
        "2026-12-17",
        "2026-12-17T03:00:01.123.456Z",
        "2026-13-45T03:00:01Z",
        "2026-12-17T03:00:01+3:00",
    ],
)
def test_parse_iso_ns_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_iso_timestamp_ns(bad)


# --------------------------------------------------------------------------
# check_backup
# --------------------------------------------------------------------------


def test_check_ok() -> None:
    cfg = ProofConfig(required_paths=("/etc/ssh/sshd_config",))
    fake = FakeRestic(
        snapshots=snapshots_json((SNAP_ID, SNAP_TIME)),
        ls=ls_ndjson(
            {"type": "dir", "name": "etc", "path": "etc"},
            {"type": "file", "name": "sshd_config", "path": "etc/ssh/sshd_config"},
        ),
    )
    res = check_backup(cfg, now_ns=NOW_NS, runner=fake)
    assert res.ok is True
    assert res.status == "ok"
    assert res.snapshot_id == SNAP_ID
    assert res.snapshot_at == SNAP_NS // 1_000_000_000
    assert res.checked_at == NOW_NS // 1_000_000_000
    assert res.age_seconds == 60
    assert res.required_total == 1
    assert res.required_found == 1
    assert res.missing_paths == ()
    assert res.config_newer_paths == ()
    assert res.error is None
    assert res.schema_version == 1
    assert fake.calls[0] == ["snapshots", "--json"]
    assert fake.calls[1] == ["ls", "--json", SNAP_ID, "--", "/etc/ssh/sshd_config"]


def test_check_passes_tags_and_host() -> None:
    cfg = ProofConfig(host="backup-host", tags=("daily", "nightly"))
    fake = FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME)))
    check_backup(cfg, now_ns=NOW_NS, runner=fake)
    assert fake.calls[0] == [
        "snapshots",
        "--tag",
        "daily",
        "--tag",
        "nightly",
        "--host",
        "backup-host",
        "--json",
    ]


def test_check_picks_newest_snapshot_regardless_of_order() -> None:
    old_time = "2026-12-16T00:00:00Z"
    new_time = "2026-12-17T00:00:00Z"
    fake = FakeRestic(snapshots=snapshots_json(("old-id", old_time), ("new-id", new_time)))
    res = check_backup(
        ProofConfig(),
        now_ns=parse_iso_timestamp_ns(new_time) + 1000,
        runner=fake,
    )
    assert res.snapshot_id == "new-id"


def test_check_age_clamped_to_zero() -> None:
    fake = FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME)))
    res = check_backup(ProofConfig(), now_ns=SNAP_NS - 5 * 1_000_000_000, runner=fake)
    assert res.ok is True
    assert res.age_seconds == 0


def test_check_no_snapshot() -> None:
    res = check_backup(ProofConfig(), now_ns=NOW_NS, runner=FakeRestic(snapshots="[]"))
    assert res.ok is False
    assert res.status == "no_snapshot"
    assert res.snapshot_id is None
    assert res.snapshot_at is None
    assert res.age_seconds is None
    assert res.error is not None


def test_check_stale_by_age() -> None:
    old_time = "2026-12-01T00:00:00Z"
    old_ns = parse_iso_timestamp_ns(old_time)
    cfg = ProofConfig(max_age_seconds=3600)
    res = check_backup(
        cfg,
        now_ns=old_ns + 7200 * 1_000_000_000,
        runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, old_time))),
    )
    assert res.ok is False
    assert res.status == "stale"
    assert res.age_seconds == 7200
    assert res.snapshot_id == SNAP_ID
    assert "max_age_seconds" in res.error


def test_check_last_ok_file_match(tmp_path: Path) -> None:
    marker = tmp_path / "last_ok"
    marker.write_text("ok")
    snap_s = SNAP_NS // 1_000_000_000
    os.utime(marker, (snap_s + 10, snap_s + 10))
    cfg = ProofConfig(last_ok_file=marker, max_skew_seconds=300)
    res = check_backup(cfg, now_ns=NOW_NS, runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME))))
    assert res.ok is True
    assert res.last_ok_skew_seconds == 10


def test_check_last_ok_file_mismatch(tmp_path: Path) -> None:
    marker = tmp_path / "last_ok"
    marker.write_text("ok")
    snap_s = SNAP_NS // 1_000_000_000
    os.utime(marker, (snap_s + 1000, snap_s + 1000))
    cfg = ProofConfig(last_ok_file=marker, max_skew_seconds=300)
    res = check_backup(cfg, now_ns=NOW_NS, runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME))))
    assert res.ok is False
    assert res.status == "stale"
    assert res.last_ok_skew_seconds == 1000
    assert "last_ok_file" in res.error


def test_check_last_ok_file_missing(tmp_path: Path) -> None:
    cfg = ProofConfig(last_ok_file=tmp_path / "ghost", max_skew_seconds=300)
    res = check_backup(cfg, now_ns=NOW_NS, runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME))))
    assert res.ok is False
    assert res.status == "stale"
    assert res.last_ok_skew_seconds is None
    assert "last_ok_file not found" in res.error


def test_check_missing_paths_including_dir_instead_of_file() -> None:
    cfg = ProofConfig(required_paths=("/etc/ssh/sshd_config", "/etc/hosts", "/etc/shadow"))
    fake = FakeRestic(
        snapshots=snapshots_json((SNAP_ID, SNAP_TIME)),
        ls=ls_ndjson(
            {"type": "file", "name": "sshd_config", "path": "etc/ssh/sshd_config"},
            {"type": "dir", "name": "shadow", "path": "etc/shadow"},
        ),
    )
    res = check_backup(cfg, now_ns=NOW_NS, runner=fake)
    assert res.ok is False
    assert res.status == "missing_paths"
    assert res.missing_paths == ("/etc/hosts", "/etc/shadow")
    assert res.required_total == 3
    assert res.required_found == 1


def test_check_ls_failure_keeps_diagnostics() -> None:
    cfg = ProofConfig(required_paths=("/etc/hosts",))
    fake = FakeRestic(
        snapshots=snapshots_json((SNAP_ID, SNAP_TIME)),
        ls_error="restic ls exited with code 1",
    )
    res = check_backup(cfg, now_ns=NOW_NS, runner=fake)
    assert res.ok is False
    assert res.status == "error"
    assert res.snapshot_id == SNAP_ID
    assert res.age_seconds == 60
    assert "restic ls" in res.error


def test_check_snapshots_error() -> None:
    fake = FakeRestic(snapshots_error="restic snapshots exited with code 2")
    res = check_backup(ProofConfig(), now_ns=NOW_NS, runner=fake)
    assert res.ok is False
    assert res.status == "error"
    assert "exited with code 2" in res.error


def test_check_invalid_snapshots_json() -> None:
    res = check_backup(ProofConfig(), now_ns=NOW_NS, runner=FakeRestic(snapshots="not json {"))
    assert res.status == "error"
    assert "invalid JSON" in res.error


def test_check_invalid_ls_ndjson() -> None:
    cfg = ProofConfig(required_paths=("/etc/hosts",))
    fake = FakeRestic(
        snapshots=snapshots_json((SNAP_ID, SNAP_TIME)),
        ls='{"type": "file", broken\n',
    )
    res = check_backup(cfg, now_ns=NOW_NS, runner=fake)
    assert res.status == "error"
    assert "invalid NDJSON" in res.error


def test_check_config_newer(tmp_path: Path) -> None:
    watch = tmp_path / "watched"
    watch.write_text("x")
    snap_s = SNAP_NS // 1_000_000_000
    os.utime(watch, (snap_s + 5, snap_s + 5))
    cfg = ProofConfig(watch_mtime_paths=(str(watch),))
    res = check_backup(cfg, now_ns=NOW_NS, runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME))))
    assert res.ok is False
    assert res.status == "config_newer"
    assert res.config_newer_paths == (str(watch),)


def test_check_watch_older_than_snapshot_is_ok(tmp_path: Path) -> None:
    watch = tmp_path / "watched"
    watch.write_text("x")
    snap_s = SNAP_NS // 1_000_000_000
    os.utime(watch, (snap_s - 5, snap_s - 5))
    cfg = ProofConfig(watch_mtime_paths=(str(watch),))
    res = check_backup(cfg, now_ns=NOW_NS, runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME))))
    assert res.ok is True
    assert res.config_newer_paths == ()


def test_check_watch_missing_is_error(tmp_path: Path) -> None:
    cfg = ProofConfig(watch_mtime_paths=(str(tmp_path / "ghost"),))
    res = check_backup(cfg, now_ns=NOW_NS, runner=FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME))))
    assert res.ok is False
    assert res.status == "error"
    assert "watch_mtime_path not found" in res.error


def test_check_priority_error_over_missing_and_newer(tmp_path: Path) -> None:
    watch = tmp_path / "watched"
    watch.write_text("x")
    snap_s = SNAP_NS // 1_000_000_000
    os.utime(watch, (snap_s + 5, snap_s + 5))
    cfg = ProofConfig(
        required_paths=("/etc/hosts",),
        watch_mtime_paths=(str(tmp_path / "ghost"), str(watch)),
        last_ok_file=tmp_path / "missing-marker",
    )
    fake = FakeRestic(
        snapshots=snapshots_json((SNAP_ID, SNAP_TIME)),
        ls=ls_ndjson({"type": "file", "name": "hosts", "path": "etc/hosts"}),
    )
    res = check_backup(cfg, now_ns=NOW_NS, runner=fake)
    assert res.status == "error"
    assert res.config_newer_paths == (str(watch),)
    assert res.missing_paths == ()
    assert res.last_ok_skew_seconds is None
    assert "watch_mtime_path not found" in res.error
    assert "last_ok_file not found" in res.error


def test_proof_result_to_dict() -> None:
    res = ProofResult(ok=False, status="missing_paths", checked_at=1700000000, missing_paths=("/etc/a",))
    data = res.to_dict()
    assert data["schema_version"] == 1
    assert data["ok"] is False
    assert data["missing_paths"] == ["/etc/a"]
    assert data["config_newer_paths"] == []
    assert data["error"] is None
    assert set(data) == {
        "schema_version",
        "ok",
        "status",
        "checked_at",
        "snapshot_id",
        "snapshot_at",
        "age_seconds",
        "required_total",
        "required_found",
        "missing_paths",
        "config_newer_paths",
        "last_ok_skew_seconds",
        "error",
    }


# --------------------------------------------------------------------------
# run_restic against a fake restic script (real subprocess, no shell)
# --------------------------------------------------------------------------


def fake_restic_script(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake-restic"
    script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    script.chmod(0o755)
    return str(script)


def test_run_restic_stdout(tmp_path: Path) -> None:
    script = fake_restic_script(tmp_path, "echo '[]'")
    out = run_restic(ProofConfig(restic_bin=script), [])
    assert out.strip() == "[]"


def test_run_restic_nonzero_sanitized(tmp_path: Path) -> None:
    script = fake_restic_script(tmp_path, "echo 'first line' >&2\necho 'second line' >&2\nexit 3")
    with pytest.raises(ResticError) as excinfo:
        run_restic(ProofConfig(restic_bin=script), ["snapshots", "--json"])
    msg = str(excinfo.value)
    assert "exited with code 3" in msg
    assert "first line second line" in msg
    assert "\n" not in msg


def test_run_restic_truncates_long_stderr(tmp_path: Path) -> None:
    script = fake_restic_script(tmp_path, "printf 'x%.0s' $(seq 1 500) >&2; echo >&2; exit 4")
    with pytest.raises(ResticError) as excinfo:
        run_restic(ProofConfig(restic_bin=script), ["ls"])
    msg = str(excinfo.value)
    assert "..." in msg
    assert len(msg) < 500


def test_run_restic_timeout(tmp_path: Path) -> None:
    script = fake_restic_script(tmp_path, "sleep 2")
    cfg = ProofConfig(restic_bin=script, timeout_seconds=1)
    with pytest.raises(ResticError, match="timed out"):
        run_restic(cfg, ["snapshots"])


def test_run_restic_missing_binary(tmp_path: Path) -> None:
    cfg = ProofConfig(restic_bin=str(tmp_path / "no-such-restic"))
    with pytest.raises(ResticError, match="not found"):
        run_restic(cfg, ["snapshots"])


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------


def test_render_json_pretty_roundtrip() -> None:
    text = render_json(make_result())
    data = json.loads(text)
    assert data["status"] == "ok"
    assert data["missing_paths"] == []
    assert "\n  " in text  # indented, not a single line
    assert text.endswith("\n")


def test_render_json_compact_single_line() -> None:
    text = render_json(make_result(missing_paths=("/etc/a",)), compact=True)
    assert text.endswith("\n")
    assert text.count("\n") == 1
    data = json.loads(text)
    assert data["missing_paths"] == ["/etc/a"]
    assert ", " not in text


def test_escape_prom_label() -> None:
    assert escape_prom_label("plain") == "plain"
    assert escape_prom_label('a"b') == 'a\\"b'
    assert escape_prom_label("a\\b") == "a\\\\b"
    assert escape_prom_label("a\nb") == "a\\nb"
    assert escape_prom_label('a\\b"c\nd') == 'a\\\\b\\"c\\nd'


def test_render_prom_golden_structure() -> None:
    res = make_result(
        ok=False,
        status="missing_paths",
        required_found=1,
        missing_paths=("/etc/a",),
        snapshot_id='we"ird\\id',
    )
    text = render_prom(res, prefix="bp")
    lines = text.splitlines()
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
    assert "# HELP bp_ok" in text
    assert "# TYPE bp_ok gauge" in lines
    assert "bp_ok 0" in lines
    assert "bp_checked_timestamp_seconds 1765940401" in lines
    assert f"bp_snapshot_timestamp_seconds {SNAP_NS // 1_000_000_000}" in text
    assert "bp_snapshot_age_seconds 60" in text
    assert "bp_required_paths_count 2" in text
    assert "bp_required_paths_found 1" in text
    assert "bp_config_newer_paths_count 0" in text
    for state in STATUS_VALUES:
        expected = 1 if state == "missing_paths" else 0
        assert f'bp_status{{state="{state}"}} {expected}' in lines
    assert 'bp_info{version="0.1.0"} 1' in lines


def test_render_prom_without_snapshot() -> None:
    res = ProofResult(
        ok=False,
        status="no_snapshot",
        checked_at=1765940401,
        error="no snapshots found in the repository",
    )
    lines = render_prom(res).splitlines()
    assert "backup_proof_ok 0" in lines
    assert not any(line.startswith("backup_proof_snapshot_timestamp_seconds") for line in lines)
    assert not any(line.startswith("backup_proof_snapshot_age_seconds") for line in lines)
    assert 'backup_proof_info{version="0.1.0"} 1' in lines
    assert 'backup_proof_status{state="no_snapshot"} 1' in lines
    assert 'backup_proof_status{state="ok"} 0' in lines


def test_render_prom_omits_snapshot_id_to_avoid_cardinality_churn() -> None:
    res = make_result(snapshot_id="a\nb")
    info_lines = [line for line in render_prom(res).splitlines() if line.startswith("backup_proof_info{")]
    assert len(info_lines) == 1
    assert info_lines[0] == 'backup_proof_info{version="0.1.0"} 1'


def test_atomic_write_mode_and_replacement(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_text("old")
    os.chmod(target, 0o600)
    atomic_write(target, "new content")
    assert target.read_text() == "new content"
    assert stat_module.S_IMODE(target.stat().st_mode) == 0o644
    assert [p.name for p in tmp_path.iterdir()] == ["out.txt"]


def test_atomic_write_custom_mode(tmp_path: Path) -> None:
    target = tmp_path / "out.prom"
    atomic_write(target, "x", mode=0o600)
    assert stat_module.S_IMODE(target.stat().st_mode) == 0o600


def test_atomic_write_cleans_tmp_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "out.txt"

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr("backup_proof.render.os.replace", boom)
    with pytest.raises(OSError):
        atomic_write(target, "data")
    assert list(tmp_path.iterdir()) == []


# --------------------------------------------------------------------------
# notify
# --------------------------------------------------------------------------


def test_build_ping_url() -> None:
    base = "https://hc-ping.example.invalid/abc"
    assert build_ping_url(base, True) == base
    assert build_ping_url(base, False) == base + "/fail"
    assert build_ping_url(base + "/", False) == base + "/fail"
    assert build_ping_url(base + "///", True) == base


def test_no_redirect_handler_blocks_all_codes() -> None:
    handler = _NoRedirectHandler()
    req = urllib.request.Request("https://hc-ping.example.invalid/abc")
    for code in (301, 302, 303, 307, 308):
        result = handler.redirect_request(req, object(), code, "Found", object(), "https://evil.example.invalid/")
        assert result is None


class _PingHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        mode = getattr(self.server, "mode", "200")
        if mode == "200":
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        elif mode == "302":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, fmt: str, *args: object) -> None:
        pass


@pytest.fixture()
def ping_server() -> http.server.ThreadingHTTPServer:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _PingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_send_healthchecks_ping_ok(ping_server: http.server.ThreadingHTTPServer) -> None:
    ping_server.mode = "200"
    url = f"http://127.0.0.1:{ping_server.server_port}/token"
    send_healthchecks_ping(url, True, timeout=5)


def test_send_healthchecks_ping_500(ping_server: http.server.ThreadingHTTPServer) -> None:
    ping_server.mode = "500"
    url = f"http://127.0.0.1:{ping_server.server_port}/token"
    with pytest.raises(NotifyError, match="HTTP 500"):
        send_healthchecks_ping(url, True, timeout=5)


def test_send_healthchecks_ping_blocks_redirect(ping_server: http.server.ThreadingHTTPServer) -> None:
    ping_server.mode = "302"
    url = f"http://127.0.0.1:{ping_server.server_port}/token"
    with pytest.raises(NotifyError, match="HTTP 302"):
        send_healthchecks_ping(url, False, timeout=5)


# --------------------------------------------------------------------------
# cli
# --------------------------------------------------------------------------


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert f"backup-proof {__version__}" in capsys.readouterr().out


def test_cli_missing_config_arg(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main([])
    assert excinfo.value.code == 2
    assert "--config" in capsys.readouterr().err


def test_cli_exit_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    cfg_path = write_config(tmp_path)
    monkeypatch.setattr(cli, "check_backup", lambda config: ProofResult(ok=True, status="ok", checked_at=1765940401))
    assert cli.main(["--config", str(cfg_path), "--no-notify"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"

    monkeypatch.setattr(
        cli,
        "check_backup",
        lambda config: ProofResult(ok=False, status="missing_paths", checked_at=1765940401, missing_paths=("/etc/a",)),
    )
    assert cli.main(["--config", str(cfg_path), "--no-notify"]) == 1

    assert cli.main(["--config", str(tmp_path / "missing.toml")]) == 2
    assert "config error" in capsys.readouterr().err


def test_cli_output_and_textfile_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = write_config(tmp_path, 'metric_prefix = "bp"\n')
    out_path = tmp_path / "result.json"
    text_path = tmp_path / "metrics.prom"
    monkeypatch.setattr(
        cli,
        "check_backup",
        lambda config: ProofResult(
            ok=False,
            status="missing_paths",
            checked_at=1765940401,
            snapshot_id=SNAP_ID,
            snapshot_at=SNAP_NS // 1_000_000_000,
            age_seconds=60,
            required_total=1,
            required_found=0,
            missing_paths=("/etc/hosts",),
        ),
    )
    code = cli.main(
        [
            "--config",
            str(cfg_path),
            "--output",
            str(out_path),
            "--textfile",
            str(text_path),
            "--no-notify",
        ]
    )
    assert code == 1
    data = json.loads(out_path.read_text())
    assert data["status"] == "missing_paths"
    prom = text_path.read_text()
    assert "bp_ok 0" in prom
    assert 'bp_status{state="missing_paths"} 1' in prom
    assert f'bp_info{{version="{__version__}"}} 1' in prom


def test_cli_format_prom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    cfg_path = write_config(tmp_path)
    monkeypatch.setattr(cli, "check_backup", lambda config: ProofResult(ok=True, status="ok", checked_at=1765940401))
    assert cli.main(["--config", str(cfg_path), "--format", "prom", "--no-notify"]) == 0
    out = capsys.readouterr().out
    assert "# TYPE backup_proof_ok gauge" in out
    assert "backup_proof_ok 1" in out


def test_cli_bad_healthchecks_url_override(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg_path = write_config(tmp_path)
    assert cli.main(["--config", str(cfg_path), "--healthchecks-url", "ftp://x"]) == 2
    assert "--healthchecks-url" in capsys.readouterr().err


def test_cli_ping_failure_does_not_break_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_path = write_config(tmp_path, 'healthchecks_url = "http://127.0.0.1:1/ping"\n')
    monkeypatch.setattr(cli, "check_backup", lambda config: ProofResult(ok=True, status="ok", checked_at=1765940401))
    assert cli.main(["--config", str(cfg_path)]) == 0
    err = capsys.readouterr().err
    assert "healthchecks ping failed" in err
    assert "/ping" not in err


def test_build_ping_url_preserves_query_on_fail() -> None:
    assert (
        build_ping_url("https://hc-ping.example.invalid/uuid-123/?create=1", False)
        == "https://hc-ping.example.invalid/uuid-123/fail?create=1"
    )


def test_check_future_snapshot_is_error() -> None:
    cfg = ProofConfig(max_skew_seconds=300)
    future_now_ns = SNAP_NS - 3600 * 1_000_000_000
    fake = FakeRestic(snapshots=snapshots_json((SNAP_ID, SNAP_TIME)))
    res = check_backup(cfg, now_ns=future_now_ns, runner=fake)
    assert res.ok is False
    assert res.status == "error"
    assert res.error is not None and "future" in res.error


def test_sanitize_stderr_redacts_credentials_and_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESTIC_REPOSITORY", "rest:https://alice:supersecret@vault.example/repo")
    script = fake_restic_script(
        tmp_path,
        "echo 'Fatal: open rest:https://alice:supersecret@vault.example/repo and sftp:bob@host/dir failed' >&2; exit 1",
    )
    with pytest.raises(ResticError) as excinfo:
        run_restic(ProofConfig(restic_bin=script), ["snapshots"])
    msg = str(excinfo.value)
    assert "supersecret" not in msg
    assert "alice" not in msg
    assert "bob@" not in msg


def test_config_rejects_newline_metric_prefix_and_comma_tags_and_relative_last_ok(tmp_path: Path) -> None:
    p1 = write_config(tmp_path, 'metric_prefix = "ok_prefix\\n"\n')
    with pytest.raises(ConfigError, match="metric_prefix"):
        load_config(p1)

    p2 = write_config(tmp_path, 'tags = ["a,b"]\n')
    with pytest.raises(ConfigError, match="tags"):
        load_config(p2)

    p3 = write_config(tmp_path, 'last_ok_file = "relative/last-ok"\n')
    with pytest.raises(ConfigError, match="last_ok_file"):
        load_config(p3)

    p4 = write_config(tmp_path, 'restic_args = ["backup"]\n')
    with pytest.raises(ConfigError, match="restic_args"):
        load_config(p4)


def test_cli_writes_textfile_even_when_output_write_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_path = write_config(tmp_path)
    bad_output = tmp_path / "no-such-dir" / "status.json"
    text_path = tmp_path / "metrics.prom"
    monkeypatch.setattr(cli, "check_backup", lambda config: ProofResult(ok=True, status="ok", checked_at=1765940401))
    code = cli.main(
        [
            "--config",
            str(cfg_path),
            "--output",
            str(bad_output),
            "--textfile",
            str(text_path),
            "--no-notify",
        ]
    )
    assert code == 2
    assert text_path.exists()
    assert "backup_proof_ok 1" in text_path.read_text()
