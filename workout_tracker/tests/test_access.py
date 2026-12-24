"""access.py: who may call the add-on's port. Each test calls from a chosen address (the socket's own, which is what
the gate goes by): Home Assistant ingress, this machine, a device on the home network, another add-on, the gateway."""
import asyncio
import json
import os
import pathlib

import pytest
from fastapi import Request
from starlette.testclient import TestClient

import access
import api
import chatlog
import coach
import ha
from conftest import ROOT, SAMPLES

INGRESS, LOOPBACK, LAN, ADDON, GATEWAY = "172.30.32.2", "127.0.0.1", "192.168.1.50", "172.30.33.5", "172.30.32.1"
LOG = {"rpe": 5, "pelvic_floor_tightness": 2, "kidney_flank_pain": 2}
READS = ("/api/status", "/api/week", "/workout/today", "/api/peloton/rides", "/api/coach/chat")


def caller(host, **kw):
    return TestClient(api.app, client=(host, 50000), follow_redirects=False, **kw)


def bearer(key=None):
    return {"Authorization": f"Bearer {key or access.key()}"}


def raw(method, path, host=LAN, query=b""):
    """One request put straight into the app, for what an HTTP client would tidy away first (a path with ".." in it,
    no caller address at all) and to look at the scope afterwards. Returns (scope, status)."""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": query, "root_path": "", "headers": [],
             "client": (host, 50000) if host else None, "server": ("testserver", 80)}
    sent, body = [], [{"type": "http.request", "body": b"", "more_body": False}]

    async def receive():
        if body:
            return body.pop()
        await asyncio.Event().wait()      # like a real server: nothing more arrives until the caller hangs up

    async def send(message):
        sent.append(message)
    asyncio.run(api.app(scope, receive, send))
    return scope, sent[0]["status"]


def set_option(value):
    """The access_key option as the Configuration tab leaves it, then a restart."""
    pathlib.Path(access.OPTIONS_PATH).write_text(json.dumps({"access_key": value}), encoding="utf-8")
    access._key["value"] = None


@pytest.fixture(autouse=True)
def no_claude_program(monkeypatch):
    monkeypatch.setattr(coach, "has_token", lambda: False)     # /api/status would otherwise start the claude program


# --- Trusted by address ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("host", [INGRESS, LOOPBACK, "::1"])
def test_ingress_and_this_machine_get_everything(host):
    c = caller(host)
    page = c.get("/")
    assert page.status_code == 200 and 'id="view"' in page.text
    for path in READS + ("/api/install",):
        assert c.get(path).status_code == 200, path
    assert c.post("/workout/log", json=LOG).status_code == 200
    chatlog.add(api.DB_PATH, "user", "hello")
    assert c.delete("/api/coach/chat").json()["messages"] == []
    assert "set-cookie" not in c.get("/", params={"key": access.key()}).headers    # nothing to pair: no cookie through ingress


# --- The home network --------------------------------------------------------------------------------------------------

def test_home_network_without_the_key_is_refused():
    chatlog.add(api.DB_PATH, "user", "hello")
    key = access.key()
    c = caller(LAN)
    page = c.get("/")
    assert page.status_code == 401 and page.headers["content-type"].startswith("text/html")
    assert "Open Workouts in Home Assistant" in page.text and "Install as an app" in page.text
    assert '<form method="get" action="./">' in page.text and 'name="key"' in page.text      # where the link is pasted
    assert "didn't work" not in page.text                           # nothing was tried yet
    assert key not in page.text and "set-cookie" not in page.headers
    for method, path in [("GET", p) for p in READS] + [
            ("POST", "/workout/log"), ("DELETE", "/api/coach/chat"), ("POST", "/api/week/reset"), ("GET", "/api/install"),
            ("GET", "/api/settings"), ("PUT", "/api/settings"), ("POST", "/api/garmin/disconnect"), ("GET", "/no/such/page")]:
        r = c.request(method, path, json=LOG)
        assert r.status_code == 401 and r.headers["content-type"] == "application/json", (method, path)
        assert list(r.json()) == ["detail"] and key not in r.text
    assert len(chatlog.messages(api.DB_PATH)) == 1                  # the delete never ran
    # a browser opening any other address gets the page too, not JSON
    r = c.get("/api/plan", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    assert r.status_code == 401 and r.text == page.text


def test_home_network_with_the_key():
    chatlog.add(api.DB_PATH, "user", "hello")
    c = caller(LAN, headers=bearer())
    assert c.get("/").status_code == 200
    for path in READS:
        assert c.get(path).status_code == 200, path
    assert c.post("/workout/log", json=LOG).status_code == 200
    assert c.delete("/api/coach/chat").json()["messages"] == []
    assert caller(LAN, headers={"Authorization": "bearer   " + access.key()}).get("/api/week").status_code == 200


def test_a_wrong_key_is_the_same_as_no_key():
    key = access.key()
    c = caller(LAN)
    none = c.get("/api/week")
    for auth in ("Bearer nope", "Bearer " + key[:-1], "Bearer " + key + "x", "Bearer ", key, "Basic " + key,
                 "Bearer cl\u00e9".encode()):
        r = c.get("/api/week", headers={"Authorization": auth})
        assert (r.status_code, r.json()) == (401, none.json()), auth
    # on the page, a key that was tried and didn't fit is said so (in a home-screen app there is nowhere else to
    # find out); nothing else differs, and what was tried is not shown back
    wrong = c.get("/", params={"key": "nope-nope-nope"})
    assert wrong.status_code == 401 and "set-cookie" not in wrong.headers
    assert "That link didn't work" in wrong.text and "nope-nope-nope" not in wrong.text and key not in wrong.text
    assert wrong.text.replace(access.TRIED, "") == c.get("/").text
    assert c.get("/", params={"key": ""}).text == c.get("/").text        # the form sent empty: nothing was tried
    assert c.get("/api/week", params={"key": key}).status_code == 401     # the key on an address only works on the page
    for cookie in ("nope", key):                                            # the cookie holds a digest, not the key
        assert caller(LAN, cookies={access.COOKIE: cookie}).get("/api/week").status_code == 401


def test_the_install_link_pairs_a_phone():
    chatlog.add(api.DB_PATH, "user", "hello")
    key = access.key()
    c = caller(LAN)
    r = c.get("/", params={"key": key})
    assert r.status_code == 303 and r.headers["location"] == "./"
    name, _, value = r.headers["set-cookie"].split(";")[0].partition("=")
    assert name == access.COOKIE and value and key not in r.headers["set-cookie"]
    attrs = {a.strip().lower() for a in r.headers["set-cookie"].split(";")[1:]}
    assert attrs == {"httponly", "samesite=lax", "path=/", "max-age=31536000"}       # a year; not "secure" (plain http)
    # the cookie is all the phone needs from then on
    assert c.get("/").status_code == 200
    for path in READS:
        assert c.get(path).status_code == 200, path
    assert c.delete("/api/coach/chat").json()["messages"] == []
    assert c.get("/", params={"key": key}).status_code == 303                # opened again: still sent on to the plain address
    assert caller(LAN).get("/api/week").status_code == 401                   # another device has no cookie
    # a browser follows the redirect and lands on the page, with no key left in the address
    browser = TestClient(api.app, client=(LAN, 50000))
    landed = browser.get("/", params={"key": key})
    assert landed.status_code == 200 and 'id="view"' in landed.text and "key" not in str(landed.url)


def test_the_pages_own_files_need_no_key():
    c = caller(LAN)
    for path in ("/sw.js", "/static/app.js", "/static/app.css", "/static/manifest.webmanifest", "/static/icon-192.png",
                 "/static/icon-512.png", "/static/icon-maskable-512.png", "/static/apple-touch-icon.png",
                 "/static/fonts/atkinson-hyperlegible-next-latin.woff2"):
        assert c.get(path).status_code == 200, path
    # everything the page and the manifest ask for before the app can sign in is under /static/
    index = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'href="static/manifest.webmanifest"' in index and 'href="static/icon-192.png"' in index
    assert all("/" not in icon["src"] for icon in json.loads((ROOT / "static" / "manifest.webmanifest").read_text(encoding="utf-8"))["icons"])
    # reading only, and the folder can't be climbed out of
    assert c.post("/static/app.js").status_code == 401
    assert c.post("/sw.js").status_code == 401
    assert raw("GET", "/static/../api/status")[1] == 404
    assert raw("GET", "/static/../../config.yaml")[1] == 404
    assert raw("GET", "//api/status")[1] == 401


# --- Ride uploads: the bike's board has no key ---------------------------------------------------------------------------

def test_ride_uploads_need_no_key_but_reading_them_does(sample_ride):
    c = caller(LAN)
    assert c.post("/api/peloton/rides", json=sample_ride).json()["created"] is True
    r = c.post("/api/peloton/rides/csv", params={"start": "2026-11-30T06:15:00", "ride_id": "csv-1"},
               content=(SAMPLES / "peloton_ride.csv").read_bytes(), headers={"Content-Type": "text/csv"})
    assert r.status_code == 200
    for method, path in (("GET", "/api/peloton/rides"), ("GET", "/api/peloton/rides/sample-ride-0001"),
                         ("POST", "/api/peloton/rides/ignore"), ("POST", "/api/peloton/rides/"),
                         ("PUT", "/api/peloton/rides"), ("DELETE", "/api/peloton/rides/csv")):
        assert c.request(method, path, json={"ids": ["sample-ride-0001"]}).status_code == 401, (method, path)
    rides = caller(INGRESS).get("/api/peloton/rides").json()["rides"]
    assert sorted(x["ride_id"] for x in rides) == ["csv-1", "sample-ride-0001"] and {x["status"] for x in rides} == {"new"}


def test_an_upload_is_cut_off_at_the_size_limit(monkeypatch, sample_ride):
    monkeypatch.setattr(access, "UPLOAD_MAX_BYTES", 2000)              # the sample ride is about 16 kB as JSON
    csv = (SAMPLES / "peloton_ride.csv").read_bytes()
    for c in (caller(LAN), caller(INGRESS)):
        big = c.post("/api/peloton/rides", json=sample_ride)
        assert big.status_code == 413 and "too big" in big.json()["detail"]
        assert c.post("/api/peloton/rides/csv", content=csv, headers={"Content-Type": "text/csv"}).status_code == 413

    def pieces():                                                      # sent in pieces: no Content-Length to go by
        yield csv[:1500]
        yield csv[1500:]
    assert caller(LAN).post("/api/peloton/rides/csv", content=pieces()).status_code == 413
    assert caller(INGRESS).get("/api/peloton/rides").json()["rides"] == []
    monkeypatch.setattr(access, "UPLOAD_MAX_BYTES", 20000)
    assert caller(LAN).post("/api/peloton/rides", json=sample_ride).status_code == 200


# --- Other add-ons, and the gateway that only looks like one --------------------------------------------------------------

def test_another_add_on_gets_its_three_routes_and_nothing_else():
    c = caller(ADDON)
    assert c.get("/workout/today").status_code == 200                          # Claude Terminal
    assert c.post("/workout/log", json=LOG).status_code == 200
    assert c.get("/api/week", params={"offset": 1}).status_code == 200         # Daily Briefing
    for method, path in (("GET", "/"), ("GET", "/api/status"), ("GET", "/api/plan"), ("GET", "/api/install"),
                         ("GET", "/api/peloton/rides"), ("POST", "/api/week/reset"), ("POST", "/api/week"),
                         ("POST", "/workout/today"), ("GET", "/workout/log"), ("GET", "/workout/today/"),
                         ("DELETE", "/api/coach/chat")):
        assert c.request(method, path).status_code == 401, (method, path)
    assert c.get("/api/status", headers=bearer()).status_code == 200
    assert caller("172.30.32.9").get("/api/week").status_code == 200           # anywhere in 172.30.32.0/23
    assert caller("172.30.34.5").get("/api/week").status_code == 401           # but not just outside it


def test_the_gateway_counts_as_the_home_network():
    c = caller(GATEWAY)
    assert c.get("/").status_code == 401
    for path in ("/api/week", "/workout/today", "/api/status"):
        assert c.get(path).status_code == 401, path
    assert c.post("/workout/log", json=LOG).status_code == 401
    assert c.get("/static/app.js").status_code == 200
    assert c.get("/api/week", headers=bearer()).status_code == 200


def test_a_forwarded_header_changes_nothing():
    claims = {"X-Forwarded-For": INGRESS, "X-Real-IP": INGRESS, "Forwarded": f"for={INGRESS}"}
    for host in (LAN, ADDON, GATEWAY):
        c = caller(host, headers=claims)
        assert c.get("/api/status").status_code == 401 and c.get("/").status_code == 401, host
        assert c.delete("/api/coach/chat").status_code == 401, host
    # ingress really does send the visitor's own address in this header; it stays trusted
    assert caller(INGRESS, headers={"X-Forwarded-For": LAN}).get("/api/status").status_code == 200
    # and uvicorn is told not to rewrite the caller's address from the header
    assert "--no-proxy-headers" in (ROOT / "run.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize("host", ["testclient", "localhost", "172.30.32.2.example", "172.30.32.02", "::ffff:172.30.32.2",
                                  "127.0.0.2", ""])
def test_an_address_that_isnt_exactly_a_trusted_one_is_a_stranger(host):
    assert caller(host).get("/api/status").status_code == 401
    assert caller(host).get("/workout/today").status_code == 401


def test_no_address_at_all_is_a_stranger():
    assert raw("GET", "/api/status", host=None)[1] == 401
    assert TestClient(api.app).get("/api/status").status_code == 401           # TestClient's own default, "testclient"


def test_the_link_can_be_pasted_into_the_sign_in_page():
    # a home-screen app has no address bar, so the page takes the whole install link (or just the key) in its box
    key = access.key()
    link = access.pairing_link("http://192.168.1.10:8501/")
    for pasted in (link, f"  {link}\n", link.replace("192.168.1.10", "homeassistant.local"), key, f" {key} "):
        phone = caller(LAN)
        r = phone.get("/", params={"key": pasted})
        assert r.status_code == 303 and r.headers["location"] == "./", pasted
        assert phone.get("/api/week").status_code == 200
    for pasted in ("http://192.168.1.10:8501/", "http://192.168.1.10:8501/?key=", link[:-1], "key=", "?key=nope",
                   "http://192.168.1.10:8501/?other=" + key):
        r = caller(LAN).get("/", params={"key": pasted})
        assert r.status_code == 401 and "That link didn't work" in r.text and "set-cookie" not in r.headers, pasted


def test_a_phone_in_use_is_never_signed_out_by_the_date():
    phone = caller(LAN)
    first = phone.get("/", params={"key": access.key()}).headers["set-cookie"]
    again = phone.get("/")                                            # opening the app hands the cookie over afresh
    assert again.status_code == 200 and again.headers["set-cookie"] == first and "max-age=31536000" in first.lower()
    for path in ("/api/week", "/api/status", "/static/app.js"):
        assert "set-cookie" not in phone.get(path).headers, path
    assert "set-cookie" not in caller(LAN, headers=bearer()).get("/").headers      # a script has no cookie to renew
    assert "set-cookie" not in caller(INGRESS).get("/").headers
    assert "set-cookie" not in caller(LAN, cookies={access.COOKIE: "nope"}).get("/").headers


def test_a_websocket_from_outside_is_closed():
    def ask(host):
        sent = []

        async def receive():
            return {"type": "websocket.connect"}

        async def send(message):
            sent.append(message)
        asyncio.run(access.Gate(api.app.router)({"type": "websocket", "path": "/api/week", "headers": [],
                                                 "client": (host, 50000) if host else None}, receive, send))
        return sent
    for host in (LAN, ADDON, GATEWAY, None):
        assert ask(host) == [{"type": "websocket.close", "code": 1008}], host


# --- The key itself ------------------------------------------------------------------------------------------------------

def test_the_key_is_made_once_and_kept():
    assert not os.path.exists(access.KEY_PATH)
    first = access.key()
    assert len(first) >= 43 and pathlib.Path(access.KEY_PATH).read_text() == first
    if os.name == "posix":
        assert os.stat(access.KEY_PATH).st_mode & 0o777 == 0o600
    access._key["value"] = None                                        # as after a restart
    assert access.key() == first
    os.remove(access.KEY_PATH)
    assert access.key() == first                                       # read once; not looked up again while running
    access._key["value"] = None
    assert access.key() != first                                       # nothing kept: a new one is made


def test_the_access_key_option_wins_over_the_kept_key():
    made = access.key()
    set_option("  from-the-configuration-tab \n")
    assert access.key() == "from-the-configuration-tab"
    c = caller(LAN)
    assert c.get("/api/week", headers=bearer("from-the-configuration-tab")).status_code == 200
    assert c.get("/api/week", headers=bearer(made)).status_code == 401
    set_option("")
    assert access.key() == made                                        # blank again: back to the add-on's own
    pathlib.Path(access.OPTIONS_PATH).write_text("{not json", encoding="utf-8")
    access._key["value"] = None
    assert access.key() == made


def test_a_short_access_key_is_not_used(capsys):
    made = access.key()
    for short in ("1234", "fifteen-chars-x"):
        set_option(short)
        assert access.key() == made                                   # the add-on's own key stays in charge
        assert caller(LAN, headers=bearer(short)).get("/api/week").status_code == 401
        assert caller(LAN).get("/", params={"key": short}).status_code == 401
    out = "".join(capsys.readouterr())
    assert "shorter than 16 characters" in out and "1234" not in out and made not in out
    set_option("sixteen-chars-xx")
    assert access.key() == "sixteen-chars-xx"


def test_the_shared_secrets_file_never_sets_the_access_key(monkeypatch, tmp_path):
    # addon_secrets.json has an api_token (Budget's, which Daily Briefing also holds). The install link shows this
    # add-on's key, so it must not turn out to be that one.
    import shared_secrets
    options, shared = tmp_path / "options.json", tmp_path / "addon_secrets.json"
    options.write_text(json.dumps({"access_key": "", "api_ninjas_key": ""}), encoding="utf-8")
    shared.write_text(json.dumps({"api_token": "the-budget-add-ons-token", "api_ninjas_key": "ninjas"}), encoding="utf-8")
    monkeypatch.setattr(shared_secrets, "OPTIONS", str(options))
    monkeypatch.setattr(shared_secrets, "CANDIDATES", [str(shared)])
    shared_secrets.main()
    filled = json.loads(options.read_text(encoding="utf-8"))
    assert filled == {"access_key": "", "api_ninjas_key": "ninjas"}
    assert access.key() != "the-budget-add-ons-token"


def test_an_access_key_with_odd_characters_still_works():
    token = "cl\u00e9; secr\u00e8te=1&2"
    set_option(token)
    c = caller(LAN)
    assert c.get("/api/week", headers={"Authorization": f"Bearer {token}".encode()}).status_code == 200
    link = access.pairing_link("http://192.168.1.10:8501/")
    assert link.startswith("http://192.168.1.10:8501/?key=") and ";" not in link and "&" not in link
    assert c.get(link.removeprefix("http://192.168.1.10:8501")).status_code == 303
    assert c.get("/api/week").status_code == 200


def test_a_key_that_cant_be_saved_still_guards_the_port(monkeypatch, tmp_path, capsys):
    (tmp_path / "a-file").write_text("")
    monkeypatch.setattr(access, "KEY_PATH", str(tmp_path / "a-file" / "access_key"))     # no folder can be made there
    key = access.key()
    assert key and access.key() == key
    assert caller(LAN).get("/api/week").status_code == 401
    assert caller(LAN, headers=bearer(key)).get("/api/week").status_code == 200
    out = "".join(capsys.readouterr())
    assert "could not save the access key" in out and key not in out


def test_the_key_stays_out_of_the_servers_log_line():
    # uvicorn writes "GET /?key=..." from the request's scope when the answer starts, so the gate empties it first
    key = access.key().encode()
    scope, status = raw("GET", "/", query=b"key=" + key)
    assert status == 303 and scope["query_string"] == b""
    scope, status = raw("GET", "/", query=b"key=" + key[:-1])           # a near miss is not logged either
    assert status == 401 and scope["query_string"] == b""
    assert raw("GET", "/", host=INGRESS, query=b"key=" + key)[0]["query_string"] == b""
    assert raw("GET", "/api/week", host=INGRESS, query=b"offset=1")[0]["query_string"] == b"offset=1"


# --- The install link ----------------------------------------------------------------------------------------------------

def test_the_install_link_carries_the_key_only_for_signed_in_callers(monkeypatch):
    monkeypatch.setattr(ha, "direct_address", lambda: {"url": "http://192.168.1.10:8501/", "port": 8501,
                                                       "host": "192.168.1.10", "fallback": "http://homeassistant.local:8501/"})
    key = access.key()
    for c in (caller(INGRESS), caller(LOOPBACK), caller(LAN, headers=bearer())):
        info = c.get("/api/install").json()
        assert info["url"] == f"http://192.168.1.10:8501/?key={key}"
        assert info["fallback"] == f"http://homeassistant.local:8501/?key={key}"
    for host in (LAN, ADDON, GATEWAY):
        r = caller(host).get("/api/install")
        assert r.status_code == 401 and key not in r.text, host
    # the link does what the page says: opening it signs that phone in
    phone = caller(LAN)
    assert phone.get(info["url"].removeprefix("http://192.168.1.10:8501")).status_code == 303
    assert phone.get("/api/install").json()["url"] == info["url"]
    # the route itself only adds the key for a caller the gate marked as signed in
    plain = api.install_info(Request({"type": "http"}))
    assert plain["url"] == "http://192.168.1.10:8501/" and key not in json.dumps(plain)
    # port not published: there is no link to put a key on
    monkeypatch.setattr(ha, "direct_address", lambda: {"url": None, "port": None, "host": None, "fallback": None})
    assert caller(INGRESS).get("/api/install").json() == {"url": None, "port": None, "host": None, "fallback": None}
