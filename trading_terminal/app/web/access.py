"""Who may use the terminal.

Home Assistant's ingress proxy checks the Home Assistant login before it passes a request on, and it always calls
from one address on the add-on network, so it gets everything. Nobody else does by default: not another add-on (they
share that network and can reach this port without any login), and not a device on the home network when the
add-on's port is opened in its Network section.

Those callers need the access key from the add-on's `access_key` option. With no key set they are refused, so
Home Assistant is the only way in. A browser is given the key once, as http://<address>:8501/?key=<key>, and keeps a
cookie from then on; a program sends `Authorization: Bearer <key>`.

Run on your own PC the server listens on 127.0.0.1 only, and callers from that same computer need no key.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

INGRESS = "172.30.32.2"  # the Supervisor's ingress proxy: fixed on Home Assistant's add-on network
COOKIE = "tt_access"
COOKIE_DAYS = 30
KEY_MIN = 16  # shorter keys could be guessed over the network, so they count as not set

# Drawn with the terminal's own paper, ink and cobalt (static/app.css), which is a light design on any device.
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>Trading Terminal</title>
<style>
  body { margin: 0; font: 400 16px/1.5 Archivo, system-ui, -apple-system, "Segoe UI", sans-serif; background: #F4F5F1; color: #16181B; }
  header { background: #16181B; color: #D9DBE0; padding: 18px 20px; font-weight: 700; border-bottom: 4px solid #2B3FB0; }
  main { max-width: 34rem; padding: 28px 20px; }
  h1 { font-size: 1.25rem; margin: 0 0 .5rem; }
  p { margin: 0 0 1rem; }
  .more { color: #44494F; }
  code { font: inherit; font-weight: 600; overflow-wrap: anywhere; }
</style>
<header>Trading Terminal</header>
<main><h1>Open Trading from Home Assistant</h1>
<p>This address doesn't sign you in. Open <b>Trading</b> from the Home Assistant sidebar instead.</p>
<p class="more">To use this address directly, set an <code>access_key</code> of at least 16 characters on the add-on's
Configuration tab and restart the add-on. Then open this address once with <code>?key=</code> and your key on the end.</p>
</main></html>"""


def key() -> str:
    """The access key from the add-on options, or "" when there isn't a usable one."""
    k = os.getenv("ACCESS_KEY", "").strip()
    return k if len(k) >= KEY_MIN else ""


def _loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def trusted(peer: str) -> bool:
    """Callers that need no key: Home Assistant's ingress proxy, and this computer itself when the server
    listens on this computer only (the default outside the add-on; the add-on sets HOST to 0.0.0.0)."""
    return peer == INGRESS or (_loopback(peer) and _loopback(os.getenv("HOST", "127.0.0.1").strip()))


def _cookie_value(k: str) -> str:
    # Not the key itself, so a copied cookie doesn't hand over the key; changing the key ends every session.
    return hmac.new(k.encode(), b"trading-terminal browser session", hashlib.sha256).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def _headers(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}


def has_key(headers: dict[str, str]) -> bool:
    k = key()
    if not k:
        return False
    auth = headers.get("authorization", "")
    if auth[:7].lower() == "bearer " and _same(auth[7:].strip(), k):
        return True
    try:
        sent = SimpleCookie(headers.get("cookie", "")).get(COOKIE)
    except Exception:
        sent = None
    return bool(sent) and _same(sent.value, _cookie_value(k))


class Guard:
    """ASGI wrapper around the whole app (pages, API, static files): the checks above, before anything else runs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        peer = (scope.get("client") or ("",))[0]
        if trusted(peer):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})
        headers = _headers(scope)
        if has_key(headers):
            return await self.app(scope, receive, send)
        k = key()
        if k and scope["method"] == "GET" and scope["path"] == "/":
            given = (parse_qs(scope.get("query_string", b"").decode("latin-1")).get("key") or [""])[0]
            if given and _same(given, k):
                # Signed in: keep a cookie and reload without the key, so it doesn't stay in the address bar.
                cookie = f"{COOKIE}={_cookie_value(k)}; Max-Age={COOKIE_DAYS * 86400}; Path=/; HttpOnly; SameSite=Lax"
                return await _reply(send, 303, b"", [(b"location", b"./"), (b"set-cookie", cookie.encode())])
        if scope["method"] == "GET" and "text/html" in headers.get("accept", ""):
            return await _reply(send, 401, PAGE.encode(), [(b"content-type", b"text/html; charset=utf-8")])
        body = json.dumps({"error": "Open the terminal from Home Assistant, or send the add-on's access key."})
        await _reply(send, 401, body.encode(), [(b"content-type", b"application/json")])


async def _reply(send, status: int, body: bytes, headers: list) -> None:
    headers = [*headers, (b"cache-control", b"no-store"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
