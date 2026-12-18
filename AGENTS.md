# Contributor and agent guidelines

If an untracked `AGENTS.local.md` file exists in this workspace, read it too (never commit it).

## Standards

- Keep runtime dependencies at zero (Python 3.12+ standard library only).
- Never commit secrets, personal IP addresses, private hostnames, or internal infrastructure paths.
- Before any commit or release tag, run `make check` (`ruff`, `mypy`, `pytest`, `bandit`, `scripts/build-site.py --check`, `node --check`).
- When cutting a release `vX.Y.Z`, update `pyproject.toml`, `src/backup_proof/__init__.py`, `scripts/build-site.py` (`VERSION` and `LASTMOD`), `CHANGELOG.md`, `README.md`, and `README.ru.md`, then regenerate `site/` with `python3 scripts/build-site.py`.
