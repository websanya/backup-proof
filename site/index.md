# backup-proof

Zero-dependency Python 3.12+ CLI that verifies Restic snapshot freshness, required files inside the snapshot, and local config drift.

- Project page: https://websanya.github.io/backup-proof/
- Repository: https://github.com/websanya/backup-proof
- Version: 0.1.0
- License: MIT

## Checks

1. Snapshot freshness (`restic snapshots --json`, threshold `max_age_seconds`).
2. Optional `last_ok_file` mtime alignment within `max_skew_seconds`.
3. Required regular-file presence inside the snapshot (`restic ls --json`).
4. Local `watch_mtime_paths` drift detection (`config_newer`).

## Outputs

- Structured JSON (`--format json`, `--output`) for Zabbix and custom scripts.
- Prometheus textfile metrics (`--format prom`, `--textfile`) for `node_exporter`.
- Healthchecks pings (`--healthchecks-url`) with HTTP redirects disabled.
