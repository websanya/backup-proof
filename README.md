# backup-proof

[Русская версия](README.ru.md) | [Project page](https://websanya.github.io/backup-proof/)

[![CI](https://github.com/websanya/backup-proof/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/websanya/backup-proof/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/websanya/backup-proof)](https://github.com/websanya/backup-proof/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](pyproject.toml)

A small Python CLI that verifies Restic backups by inspecting the latest snapshot, checking required files inside it, and flagging local configs modified after that snapshot was taken.

Exit code `0` from `restic backup` tells you the command finished. It does not prove that a specific dump landed in the snapshot, that a systemd timer ran on schedule, or that someone did not edit `/etc/app/config.yaml` three hours after the nightly run. `backup-proof` checks all three and emits structured JSON, Prometheus textfile metrics, and optional Healthchecks pings.

## What it checks

1. Snapshot freshness. Runs `restic snapshots --json` (with optional `host` and `tags` filters), picks the newest snapshot by timestamp, and fails with `stale` if its age exceeds `max_age_seconds` (default `108000`, 30 hours) or `no_snapshot` if the repository returns nothing.
2. Local marker skew (optional). When `last_ok_file` is configured, compares that file's mtime with the snapshot timestamp and fails with `stale` if the marker is missing or drifts beyond `max_skew_seconds` (default `300`).
3. Required files inside the snapshot. Runs `restic ls --json <snapshot_id> -- <paths...>` and verifies every configured path is present as a regular file (`type == "file"`). Missing paths or directories in place of files set status to `missing_paths`.
4. Config drift since the last snapshot. Stats every path in `watch_mtime_paths` locally and flags any file whose `mtime` is newer than the snapshot timestamp (`config_newer`).

Status priority when multiple checks fail at once is `error`, `no_snapshot`, `stale`, `missing_paths`, `config_newer`, then `ok`. Diagnostic fields (`missing_paths`, `config_newer_paths`, `age_seconds`, `snapshot_id`) are still populated so a single run shows the full picture.

## Non-goals

- `backup-proof` does not run backups, prune repositories, or replace `restic check --read-data`. Pair it with periodic repository integrity checks.
- It does not decrypt or restore file contents. Presence as a regular file in `restic ls --json` is what it proves.
- It targets Linux and macOS hosts with Python 3.12+ and an existing `restic` binary. Zero third-party runtime dependencies.

## Installation

Install from a release wheel or directly from source into an isolated virtual environment:

```bash
python3 -m venv /opt/backup-proof/venv
/opt/backup-proof/venv/bin/pip install backup-proof-0.1.0-py3-none-any.whl
```

For local development:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
make check
```

## Configuration

Copy [`backup-proof.example.toml`](backup-proof.example.toml) to `/etc/backup-proof/config.toml`:

```toml
restic_bin = "restic"
restic_args = ["--no-lock"]
host = "app-server-01"
tags = ["nightly"]
max_age_seconds = 108000
last_ok_file = "/var/lib/backup-job/last-ok"
max_skew_seconds = 300
timeout_seconds = 120

required_paths = [
  "/etc/app/config.yaml",
  "/var/backups/postgres/latest.sql.gz",
]

watch_mtime_paths = [
  "/etc/app/config.yaml",
  "/etc/systemd/system/app.service",
]
```

Keep `RESTIC_REPOSITORY`, `RESTIC_PASSWORD_FILE`, and any backend storage keys in a separate root-readable `EnvironmentFile` (`0600`), never inside the TOML config.

## Usage

Run a check and print JSON to stdout:

```bash
backup-proof --config /etc/backup-proof/config.toml --format json
```

Write JSON for Zabbix (or custom collectors) and a Prometheus textfile for `node_exporter` in a single pass:

```bash
backup-proof \
  --config /etc/backup-proof/config.toml \
  --format json \
  --output /var/lib/backup-proof/status.json \
  --textfile /var/lib/node_exporter/textfile_collector/backup_proof.prom
```

Output flags:

- `--format json|prom` selects stdout or `--output` format (default `json`).
- `--compact` emits single-line JSON.
- `--output <path>` writes the selected format atomically (`0640`).
- `--textfile <path>` writes Prometheus exposition metrics atomically (`0644`) regardless of `--format`.
- `--healthchecks-url <url>` overrides `healthchecks_url` from the config (prefer putting it in a `0640` config file so it stays out of process listings); `--no-notify` suppresses pings.

Exit codes:

- `0` when `ok` is `true`
- `1` when any verification check fails (`stale`, `missing_paths`, `config_newer`, `no_snapshot`, or `error`)
- `2` when the TOML config or CLI arguments are invalid

## Output examples

JSON (`schema_version = 1`):

```json
{
  "schema_version": 1,
  "ok": true,
  "status": "ok",
  "checked_at": 1765944000,
  "snapshot_id": "a1b2c3d4",
  "snapshot_at": 1765940400,
  "age_seconds": 3600,
  "required_total": 2,
  "required_found": 2,
  "missing_paths": [],
  "config_newer_paths": [],
  "last_ok_skew_seconds": 4,
  "error": null
}
```

Prometheus textfile (`--format prom` or `--textfile`):

```text
# HELP backup_proof_ok Whether the latest backup passed all verification checks (1=ok, 0=failed).
# TYPE backup_proof_ok gauge
backup_proof_ok 1
# HELP backup_proof_checked_timestamp_seconds Unix timestamp when the verification ran.
# TYPE backup_proof_checked_timestamp_seconds gauge
backup_proof_checked_timestamp_seconds 1765944000
# HELP backup_proof_snapshot_timestamp_seconds Unix timestamp of the latest matching snapshot.
# TYPE backup_proof_snapshot_timestamp_seconds gauge
backup_proof_snapshot_timestamp_seconds 1765940400
# HELP backup_proof_snapshot_age_seconds Age of the latest matching snapshot in seconds.
# TYPE backup_proof_snapshot_age_seconds gauge
backup_proof_snapshot_age_seconds 3600
# HELP backup_proof_required_paths_count Number of required paths checked in the snapshot.
# TYPE backup_proof_required_paths_count gauge
backup_proof_required_paths_count 2
# HELP backup_proof_required_paths_found Number of required paths found in the snapshot.
# TYPE backup_proof_required_paths_found gauge
backup_proof_required_paths_found 2
# HELP backup_proof_config_newer_paths_count Number of watched local paths modified after the snapshot.
# TYPE backup_proof_config_newer_paths_count gauge
backup_proof_config_newer_paths_count 0
# HELP backup_proof_status Backup proof status (1 for the current state, 0 for the rest).
# TYPE backup_proof_status gauge
backup_proof_status{state="ok"} 1
backup_proof_status{state="stale"} 0
backup_proof_status{state="missing_paths"} 0
backup_proof_status{state="config_newer"} 0
backup_proof_status{state="no_snapshot"} 0
backup_proof_status{state="error"} 0
# HELP backup_proof_info Constant metric carrying backup-proof version metadata.
# TYPE backup_proof_info gauge
backup_proof_info{version="0.1.0"} 1
```

## Systemd integration

Hardened unit templates live in [`systemd/backup-proof.service`](systemd/backup-proof.service) and [`systemd/backup-proof.timer`](systemd/backup-proof.timer). The service runs as an unprivileged user with `ProtectSystem=strict`, `PrivateTmp=yes`, and write access scoped to `/var/lib/backup-proof` and `/var/lib/node_exporter/textfile_collector`.

---

[Support backup-proof on Boosty](https://boosty.to/websanya)

## License

MIT. See [LICENSE](LICENSE).
