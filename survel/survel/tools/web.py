"""Web lookup.

Capability #3. Read-only, so it runs without asking -- but everything it
returns is text strangers wrote, so it is marked untrusted and Tier 6 wraps it
before the model ever sees it.

The fetch itself is guarded: http(s) only, no loopback or private addresses,
a size cap, and a timeout. An assistant that will fetch any URL a web page
tells it to is a doorway into whatever else is on your network.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.request
from html import unescape
from urllib.parse import urlparse

from . import Registry, ToolContext, ToolError, ToolResult

USER_AGENT = "Survel/0.1 (personal assistant; +https://github.com/limitless2t-ops)"
MAX_BYTES = 1_500_000
DEFAULT_CHARS = 6000

_SCRIPT_STYLE = re.compile(r"<(script|style|noscript)\b.*?</\1>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_BLANKS = re.compile(r"\n{3,}")


def _check_url(url: str, *, allow_private: bool) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ToolError(
            f"I only fetch http and https URLs; {url!r} is {parsed.scheme or 'schemeless'}."
        )
    if not parsed.hostname:
        raise ToolError(f"{url!r} has no hostname.")
    if allow_private:
        return url
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror as exc:
        raise ToolError(f"Could not resolve {parsed.hostname}: {exc}") from None
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if addr.is_loopback or addr.is_private or addr.is_link_local or addr.is_reserved:
            raise ToolError(
                f"{parsed.hostname} resolves to a private address ({addr}). "
                "I don't fetch from inside the local network. Set web.allow_private "
                "in config.toml if that is genuinely what you want."
            )
    return url


def html_to_text(html: str) -> str:
    text = _SCRIPT_STYLE.sub(" ", html)
    text = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", text, flags=re.I)
    text = _TAG.sub(" ", text)
    text = unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return _BLANKS.sub("\n\n", "\n".join(line for line in lines if line))


def register(registry: Registry) -> None:
    @registry.tool(
        "fetch_url",
        "Use this to read a web page the owner mentions or links to, when you "
        "need what is actually on the page rather than what you remember. "
        "Returns the page's readable text with the markup stripped. Read-only: "
        "it never submits forms or signs in.",
        {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The full http or https URL to read.",
                },
                "max_chars": {
                    "type": "integer",
                    "description": f"How much text to return (default {DEFAULT_CHARS}).",
                },
            },
            "required": ["url"],
        },
        returns_untrusted=True,
    )
    def fetch_url(ctx: ToolContext, url: str, max_chars: int = DEFAULT_CHARS) -> ToolResult:
        allow_private = bool(ctx.cfg.get("web.allow_private", False))
        timeout = float(ctx.cfg.get("web.timeout_seconds", 15))
        url = _check_url(url, allow_private=allow_private)
        max_chars = max(200, min(int(max_chars), 40_000))

        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                content_type = response.headers.get("Content-Type", "")
                raw = response.read(MAX_BYTES)
        except urllib.error.HTTPError as exc:
            raise ToolError(f"{url} returned HTTP {exc.code} ({exc.reason}).") from None
        except urllib.error.URLError as exc:
            raise ToolError(f"Could not reach {url}: {exc.reason}") from None
        except TimeoutError:
            raise ToolError(f"{url} took longer than {timeout:g}s to respond.") from None

        charset = "utf-8"
        if "charset=" in content_type:
            charset = content_type.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        body = raw.decode(charset, errors="replace")

        text = html_to_text(body) if "html" in content_type.lower() else body.strip()
        if not text:
            raise ToolError(f"{url} had no readable text in it.")

        truncated = len(text) > max_chars
        text = text[:max_chars]
        note = f"\n\n[truncated at {max_chars} characters]" if truncated else ""
        return ToolResult(f"Fetched {url}\n\n{text}{note}", untrusted=True)
