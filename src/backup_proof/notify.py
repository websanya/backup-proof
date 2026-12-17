"""Healthchecks ping notification that never leaks the token via redirects or logs.

The healthchecks.io ping URL embeds a secret token. Following an HTTP
redirect (301/302/303/307/308) could send that token to an unrelated host,
so :class:`_NoRedirectHandler` blocks every redirect outright: urllib falls
through to ``http_error_default`` and raises :class:`urllib.error.HTTPError`
with the 3xx code, which :func:`send_healthchecks_ping` turns into a
:class:`NotifyError` with a redacted target URL.
"""

from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request

from . import __version__


class NotifyError(RuntimeError):
    """A healthchecks ping could not be delivered."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse every HTTP redirect (301/302/303/307/308)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def redact_url(url: str) -> str:
    """Return ``scheme://host/***`` so ping tokens and query parameters never hit logs."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or "<unknown-host>"
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    scheme = parts.scheme or "https"
    return f"{scheme}://{host}/***"


def build_ping_url(base_url: str, ok: bool) -> str:
    """Build the healthchecks ping URL for a check result.

    Strips trailing slashes from the URL path while preserving any query
    string; on failure appends ``/fail`` to the path before ``?query``.
    """
    parts = urllib.parse.urlsplit(base_url.strip())
    path = parts.path.rstrip("/")
    if not ok:
        path = path + "/fail"
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


def send_healthchecks_ping(
    url: str,
    ok: bool,
    timeout: int = 10,
    user_agent: str | None = None,
) -> None:
    """Send a healthchecks ping (GET, no redirects) and require a 2xx response.

    Raises :class:`NotifyError` (with redacted URL) on transport failure,
    redirect, or a non-2xx HTTP status.
    """
    target = build_ping_url(url, ok)
    safe_target = redact_url(target)
    ua = user_agent if user_agent is not None else f"backup-proof/{__version__}"
    req = urllib.request.Request(target, method="GET")
    req.add_header("User-Agent", ua)
    opener = urllib.request.build_opener(_NoRedirectHandler())
    code: int | None = None
    try:
        with opener.open(req, timeout=timeout) as resp:
            code = resp.getcode()
    except urllib.error.HTTPError as exc:
        raise NotifyError(f"healthchecks ping to {safe_target} got HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise NotifyError(f"healthchecks ping to {safe_target} failed: {exc}") from exc
    if code is None or not 200 <= code < 300:
        raise NotifyError(f"healthchecks ping to {safe_target} got HTTP {code}")
