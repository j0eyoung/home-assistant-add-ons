"""Who may call the add-on's web server. The gate below runs before every route.

The page inside Home Assistant arrives through the Supervisor (ingress), which has already checked the Home Assistant
login, so it is trusted by its address. The same port is also published on the home network, for the home-screen app,
the other add-ons and the bike's board. There it is not open: apart from the few paths listed here, a caller needs the
access key.

  Home Assistant ingress (172.30.32.2) and this machine itself (127.0.0.1, ::1): everything.
  Anyone, no key:  GET /static/... and GET /sw.js (the page's files, manifest and icons; nothing personal), and the two
                   ride uploads, POST /api/peloton/rides and POST /api/peloton/rides/csv (the bike's board can't hold
                   a key). Uploads are cut off at UPLOAD_MAX_BYTES.
  Other add-ons (172.30.32.0/23), no key:  GET /workout/today and POST /workout/log (Claude Terminal), GET /api/week
                   (Daily Briefing). Not the gateway, 172.30.32.1: Docker can show a home-network caller as that.
  Everything else: the access key, sent as "Authorization: Bearer <key>", or the cookie a phone gets by opening
                   /?key=<key> once (the link under Records › Settings › Install as an app). A phone without the
                   cookie is shown a short page where that link can be pasted, because a home-screen app has no
                   address bar to open it in.

The key is the access_key option when one of at least KEY_MIN characters is set on the Configuration tab. Otherwise
the add-on makes one the first time it is needed and keeps it in /data, so there is always a key. It is never
printed. The option is deliberately not called api_token: shared_secrets.py would fill a blank api_token from
addon_secrets.json, that one opens other add-ons too, and this key is shown in the install link.

The caller's address is the socket's own: run.sh starts uvicorn with --no-proxy-headers, so an X-Forwarded-For header
changes nothing. An address that is missing or can't be read counts as a stranger."""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import urllib.parse

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.datastructures import MutableHeaders

OPTIONS_PATH = "/data/options.json"
KEY_PATH = os.getenv("ACCESS_KEY_PATH", "/data/access_key")
COOKIE = "workouts_access"
COOKIE_SECS = 365 * 86400
KEY_MIN = 16                      # a shorter access_key could be guessed over the network, so it is not used
UPLOAD_MAX_BYTES = 10_000_000     # the longest ride peloton.py keeps (30,000 samples) is about 6 MB as JSON

FULL = {ipaddress.ip_address(a) for a in ("172.30.32.2", "127.0.0.1", "::1")}
ADDON_NET = ipaddress.ip_network("172.30.32.0/23")
GATEWAY = ipaddress.ip_address("172.30.32.1")
UPLOADS = {"/api/peloton/rides", "/api/peloton/rides/csv"}
ADDON_ROUTES = {("GET", "/workout/today"), ("POST", "/workout/log"), ("GET", "/api/week")}

NOT_SIGNED_IN = ("Not signed in. Use the link under Records › Settings › Install as an app in Home Assistant, "
                 "or send the add-on's access key as \"Authorization: Bearer <key>\".")
# Drawn like the offline page in static/sw.js: a teal letterhead over paper, light or dark with the phone.
# The form needs no script: it opens ./?key=<what was pasted>, and the gate takes the key out of a whole link.
SIGN_IN_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Workouts</title>
<style>
  :root { --paper: #fafaf7; --ink: #1b232d; --ink-2: #4d5763; --teal: #0e6a70; --rule: #26303b; --sheet: #fff; --bad: #a3271f; }
  @media (prefers-color-scheme: dark) { :root { --paper: #121619; --ink: #e8eae5; --ink-2: #a7b0ba; --teal: #0f5d62; --rule: #c5cbd1; --sheet: #1a1f24; --bad: #ff9c8f; } }
  body { margin: 0; font: 16px/1.45 "Atkinson Hyperlegible Next", system-ui, sans-serif; background: var(--paper); color: var(--ink); }
  header { background: var(--teal); color: #fff; padding: 22px 16px 18px; font-size: 1.6rem; font-weight: 800; }
  main { padding: 22px 16px; max-width: 560px; }
  h1 { font-size: 1.1rem; margin: 0 0 6px; padding-bottom: 5px; border-bottom: 1.5px solid var(--rule); }
  p { color: var(--ink-2); margin: 10px 0 18px; }
  .bad { color: var(--bad); font-weight: 700; }
  label { display: block; font-weight: 700; margin: 0 0 6px; }
  input { font: inherit; box-sizing: border-box; width: 100%; min-height: 48px; padding: 0 12px; margin: 0 0 12px; border-radius: 3px;
    border: 1.5px solid var(--rule); background: var(--sheet); color: var(--ink); }
  button { font: inherit; font-weight: 800; min-height: 48px; padding: 0 18px; border-radius: 3px; border: 1.5px solid var(--teal);
    background: var(--teal); color: #fff; cursor: pointer; }
  input:focus-visible, button:focus-visible { outline: 3px solid var(--ink); outline-offset: 2px; }
</style>
<header>Workouts</header>
<main><h1>This device isn't signed in yet</h1>
  <!--tried-->
  <p>Open Workouts in Home Assistant, go to Records › Settings › Install as an app, and copy the link shown there.
    Open it on this device, or paste it here.</p>
  <form method="get" action="./">
    <label for="key">Link from Home Assistant</label>
    <input id="key" name="key" type="text" required autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
    <button>Sign in</button>
  </form></main></html>"""
TRIED = '<p class="bad" role="alert">That link didn\'t work. Copy it again from Home Assistant; it changes when the access key does.</p>'

_key = {"value": None}
_lock = threading.Lock()


def _option():
    try:
        with open(OPTIONS_PATH, encoding="utf-8") as f:
            token = str(json.load(f).get("access_key") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""
    if token and len(token) < KEY_MIN:
        print(f"access: access_key is shorter than {KEY_MIN} characters, so it is not used; the add-on's own key is")
        return ""
    return token


def _kept():
    """The key the add-on made for itself, read from its private folder or made and saved there now."""
    try:
        with open(KEY_PATH, encoding="utf-8") as f:
            kept = f.read().strip()
        if kept:
            return kept
    except (OSError, ValueError):
        pass
    made = secrets.token_urlsafe(32)
    try:
        os.makedirs(os.path.dirname(KEY_PATH) or ".", exist_ok=True)
        tmp = KEY_PATH + ".tmp"
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(made)
        os.chmod(tmp, 0o600)      # also when a leftover .tmp was there with other permissions
        os.replace(tmp, KEY_PATH)
    except OSError as e:
        # No /data (running outside Home Assistant): the key lasts until the server stops
        print(f"access: could not save the access key ({type(e).__name__}); "
              "phones will need the install link again after a restart")
    return made


def key():
    """The access key: the access_key option, else the add-on's own. Read once; a changed option needs a restart."""
    with _lock:
        if _key["value"] is None:
            _key["value"] = _option() or _kept()
        return _key["value"]


def _same(given, wanted):
    # As bytes: compare_digest refuses text with anything but plain ASCII in it
    return hmac.compare_digest(given.encode("utf-8", "replace"), wanted.encode("utf-8", "replace"))


def _cookie_value():
    """What the cookie holds: a digest of the key, so any access_key is safe as a cookie and the key itself is not
    handed to every other port on this address (a browser sends cookies to all of them)."""
    return hashlib.sha256(b"workouts cookie:" + key().encode("utf-8", "replace")).hexdigest()


def has_key(request):
    auth = request.headers.get("authorization", "")
    # headers arrive read as Latin-1; a key with other characters in it is sent as UTF-8
    sent = auth[7:].strip().encode("latin-1").decode("utf-8", "replace") if auth[:7].lower() == "bearer " else ""
    return _same(sent, key()) or _same(request.cookies.get(COOKIE, ""), _cookie_value())


def _key_in(given):
    """The key from what was sent as ?key=: the key itself, or a whole install link pasted into the sign-in page."""
    if "key=" in given:
        return (urllib.parse.parse_qs(urllib.parse.urlsplit(given.strip()).query).get("key") or [""])[0]
    return given.strip()


def pairing_link(address):
    """The address with the key on it. Opening it once signs that phone (or browser) in."""
    return address + "?key=" + urllib.parse.quote(key(), safe="")


def caller(host):
    """Where a request came from, by its socket address: "full" (ingress or this machine), "addon" (another add-on)
    or "other" (the home network, and anything that can't be read)."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "other"
    if ip in FULL:
        return "full"
    if ip in ADDON_NET and ip != GATEWAY:
        return "addon"
    return "other"


def _open_to(who, method, path):
    """Needs no key: the page's own files and ride uploads for anyone, three routes for the other add-ons."""
    if method == "GET" and (path == "/sw.js" or path.startswith("/static/")):
        return True
    if method == "POST" and path in UPLOADS:
        return True
    return who == "addon" and (method, path) in ADDON_ROUTES


def _cookie():
    # not "Secure": the port is plain http
    return f"{COOKIE}={_cookie_value()}; HttpOnly; Max-Age={COOKIE_SECS}; Path=/; SameSite=lax"


def _paired():
    """The right key on the address: hand over the cookie and send the browser on to the plain address, so the key
    doesn't stay in the address bar or the history."""
    return RedirectResponse("./", status_code=303, headers={"Cache-Control": "no-store", "Set-Cookie": _cookie()})


def _renewing(send):
    """Hands the cookie over again with the page, so a phone that keeps being used is never signed out by the date."""
    async def renewed(message):
        if message["type"] == "http.response.start":
            MutableHeaders(scope=message).append("Set-Cookie", _cookie())
        await send(message)
    return renewed


def _refusal(request, tried=False):
    """The same answer for no key and a wrong one: JSON, or for a browser a short page to sign in on (which says so
    when a key was tried and didn't fit)."""
    headers = {"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"}
    if (request.method, request.scope["path"]) == ("GET", "/") or "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(SIGN_IN_PAGE.replace("<!--tried-->", TRIED if tried else ""), status_code=401, headers=headers)
    return JSONResponse({"detail": NOT_SIGNED_IN}, status_code=401, headers=headers)


def _capped(receive):
    """Counts an upload as it arrives and stops it at the limit, whatever its Content-Length says."""
    seen = {"bytes": 0}

    async def counted():
        message = await receive()
        if message["type"] == "http.request":
            seen["bytes"] += len(message.get("body", b""))
            if seen["bytes"] > UPLOAD_MAX_BYTES:
                raise HTTPException(413, "That upload is too big for one ride.")
        return message
    return counted


class Gate:
    """The check every request passes first. Written as plain ASGI so it can count an upload's bytes as they arrive."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":  # the add-on has none; only a caller with full access may even ask
            if caller((scope.get("client") or ("",))[0]) == "full":
                return await self.app(scope, receive, send)
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":       # startup and shutdown
            return await self.app(scope, receive, send)
        request = Request(scope)
        method, path = scope["method"], scope["path"]
        given = request.query_params.get("key") if (method, path) == ("GET", "/") else None
        if given is not None:
            scope["query_string"] = b""   # uvicorn writes its log line from this scope: the key stays out of the log
        who = caller(request.client.host if request.client else "")
        if who == "full":
            request.state.full_access = True
        elif given is not None and _same(_key_in(given), key()):
            return await _paired()(scope, receive, send)
        elif has_key(request):
            request.state.full_access = True
            if (method, path) == ("GET", "/") and COOKIE in request.cookies:
                send = _renewing(send)
        elif not _open_to(who, method, path):
            return await _refusal(request, tried=bool(given))(scope, receive, send)
        if method == "POST" and path in UPLOADS:
            receive = _capped(receive)
        await self.app(scope, receive, send)
