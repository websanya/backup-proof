# Security policy

## Supported versions

Security fixes apply to the latest `0.x` release of `backup-proof`.

## Reporting a vulnerability

Do not open a public GitHub issue for a security vulnerability.

Use GitHub Private Vulnerability Reporting in the repository Security tab (`Report a vulnerability`). If you cannot use that form, send a note through the contact link on https://websanya.ru with the subject `backup-proof security report`.

Include steps to reproduce, the affected version, and any relevant configuration (with secrets redacted). I aim to acknowledge reports within 72 hours and publish a fix or mitigation once verified.

## Security design notes

- `backup-proof` invokes `restic` with an explicit argument list (`shell=False`) and enforces a subprocess timeout.
- Healthchecks pings disable HTTP redirects so ping tokens in URLs are never forwarded to third-party hosts.
- Output files and Prometheus textfiles are written atomically in the target directory with explicit file permissions.
- Repository credentials (`RESTIC_REPOSITORY`, `RESTIC_PASSWORD_FILE`, or cloud keys) should be provided through systemd `EnvironmentFile=` or `LoadCredential=`, never committed to configuration files.
