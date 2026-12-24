"""Refuse requests that other websites make to the local server.

The server has no login, so it checks who is calling instead. The Host header must name this PC (which stops a foreign
domain pointed at 127.0.0.1, "DNS rebinding"), and a browser's Origin header, when there is one, must be the page the
server itself served or a configured development origin (which stops foreign uploads and WebSockets; CORS does not).
Scripts and the launcher send no Origin and are allowed."""
import logging
import re
from typing import Optional
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

from app.config import settings

logger = logging.getLogger("maneframe.local_only")

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
DEFAULT_PORTS = {"http": 80, "https": 443}
# host, or [ipv6], then an optional port; nothing else (no user, path or spaces)
AUTHORITY = re.compile(r"(\[[0-9a-fA-F:.]+\]|[^\[\]:/\\@?#\s]+)(?::([0-9]{1,5}))?")
HOST_DETAIL = "This server only answers to this computer's own address. To open it from elsewhere, set PUBLIC_BASE_URL to that address."
ORIGIN_DETAIL = "Requests from other websites are not allowed."


def split_authority(value: str) -> Optional[tuple[str, Optional[int]]]:
    """(host in lower case without brackets, port or None) for "host[:port]"; None when it is malformed."""
    match = AUTHORITY.fullmatch(value)
    if not match:
        return None
    port = int(match[2]) if match[2] else None
    if port is not None and port > 65535:
        return None
    return match[1].strip("[]").lower(), port


def _public_host() -> Optional[str]:
    try:
        return urlsplit(settings.PUBLIC_BASE_URL).hostname
    except ValueError:
        return None


def host_allowed(host: str) -> bool:
    parsed = split_authority(host)
    return parsed is not None and (parsed[0] in LOCAL_HOSTS or parsed[0] == _public_host())


def origin_allowed(origin: str, host: str) -> bool:
    """Whether a request carrying this Origin header may reach the server it addressed as `host`."""
    if origin == "null":  # sandboxed frames and local files; never trusted, even with "*"
        return False
    if "*" in settings.CORS_ORIGINS or origin in settings.CORS_ORIGINS:
        return True
    scheme, separator, authority = origin.partition("://")
    default = DEFAULT_PORTS.get(scheme.lower())
    source, target = split_authority(authority), split_authority(host)
    if not separator or default is None or source is None or target is None:
        return False
    return (source[0], source[1] or default) == (target[0], target[1] or default)


def _refusal(headers: list[tuple[bytes, bytes]]) -> Optional[str]:
    """The reason to refuse a request with these headers (logged here), or None to let it through."""
    hosts = [value.decode("latin-1") for name, value in headers if name.lower() == b"host"]
    origins = [value.decode("latin-1") for name, value in headers if name.lower() == b"origin"]
    host = ", ".join(hosts)
    if len(hosts) != 1 or not host_allowed(host):
        logger.warning("Refused a request: Host %r is not allowed", host[:100])
        return HOST_DETAIL
    origin = ", ".join(origins)
    if origins and (len(origins) != 1 or not origin_allowed(origin, host)):
        logger.warning("Refused a request: Origin %r is not allowed", origin[:100])
        return ORIGIN_DETAIL
    return None


class LocalOnlyMiddleware:
    """Pure ASGI, so it covers WebSockets too and refuses before the request body is read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            detail = _refusal(scope["headers"])
            if detail:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})  # before accept: the handshake fails
                else:
                    await JSONResponse(status_code=403, content={"detail": detail})(scope, receive, send)
                return
        await self.app(scope, receive, send)
