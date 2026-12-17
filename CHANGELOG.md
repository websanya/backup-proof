# Changelog

All notable changes to `backup-proof` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-18

### Added

- Core verification engine (`backup-proof`) using Python 3.12+ standard library with zero runtime dependencies.
- Snapshot freshness verification against `max_age_seconds` and optional `last_ok_file` mtime skew window.
- Required file presence verification inside the latest Restic snapshot via `restic ls --json`.
- Config drift detection comparing local `watch_mtime_paths` against the snapshot timestamp.
- Dual output formats (`--format json` and `--format prom`) plus atomic `--output` and `--textfile` writers.
- Healthchecks ping integration with HTTP redirects disabled (`--healthchecks-url` and `--no-notify`).
- Example TOML configuration and hardened systemd service/timer templates.
