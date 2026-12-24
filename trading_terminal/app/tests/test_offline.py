"""Offline checks of the order safety rules and other pure logic. No network, no keys, no broker: every broker
here is a fake, and the outside calls are replaced. Run from the app folder:

    .venv\\Scripts\\python -m pytest -q tests/test_offline.py

(The full route check that needs the internet and real keys is tests/smoke.py.)
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("TT_TEST_DATA") or ROOT / ".smoke" / "offline")
shutil.rmtree(DATA, ignore_errors=True)
DATA.mkdir(parents=True)
# Before anything from the app is imported: paper mode, no keys (a local .env never fills these in), own data folder.
os.environ.update(DATA_DIR=str(DATA), TRADING_MODE="paper", IBKR_ENABLED="false", STREAM="off")
for k in ("ALPACA_PAPER_API_KEY", "ALPACA_PAPER_SECRET_KEY", "ALPACA_LIVE_API_KEY", "ALPACA_LIVE_SECRET_KEY",
          "FINNHUB_API_KEY", "FMP_API_KEY", "FRED_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "STORE_TYPE"):
    os.environ[k] = ""
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from terminal import alerts, config, gains, journal, pin, sources, store, tools  # noqa: E402
from terminal.brokers.base import Broker  # noqa: E402
from web import access, gate, server  # noqa: E402

PIN = "4821"


class FakeBroker(Broker):
    """Records orders instead of sending them."""

    def __init__(self, name="Fake", live=False):
        self.name, self.live, self.sent = name, live, []

    def live_account(self):
        if isinstance(self.live, Exception):
            raise self.live
        return self.live

    def account(self):
        return {"equity": 10000.0, "cash": 10000.0, "buying_power": 10000.0, "currency": "USD"}

    def positions(self):
        return []

    def submit_order(self, req):
        self.sent.append(req)
        return f"ID{len(self.sent)}"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    pin.PATH.unlink(missing_ok=True)
    pin._fails.update(n=0, until=0.0)
    journal.PATH.unlink(missing_ok=True)
    alerts.PATH.unlink(missing_ok=True)
    server._memo.clear()
    monkeypatch.setattr(server, "connect_all", lambda only=None: pytest.fail("tried to connect to a real broker"))
    monkeypatch.setattr(server, "quotes", lambda syms: {})   # no quote unless a test supplies one (see quote())
    for k in ("ACCESS_KEY", "HOST"):
        monkeypatch.delenv(k, raising=False)
    yield


def use(*brokers):
    server._brokers.update(at=time.time(), brokers={b.name: b for b in brokers}, errors={})


def order(**kw):
    return {"symbol": "AAPL", "side": "buy", "qty": 1, "type": "limit", "price": 100, "ref": 100, "confirm": True, **kw}


def quote(monkeypatch, **last):
    """The server's own quotes for this test, e.g. quote(monkeypatch, AAPL=200)."""
    monkeypatch.setattr(server, "quotes", lambda syms: {s: {"last": last[s]} for s in syms if s in last})


def teardown_module():
    shutil.rmtree(DATA, ignore_errors=True)


# ---------- trade PIN and broker choice ----------
def test_paper_session_needs_no_pin():
    fake = FakeBroker()
    use(fake)
    assert server.order_submit_api({}, order(broker="Fake"), {})["id"] == "ID1"


def test_live_ibkr_login_in_paper_mode_needs_the_pin():
    fake = FakeBroker(live=True)
    use(fake)
    with pytest.raises(ValueError, match="Set a trade PIN"):
        server.order_submit_api({}, order(broker="Fake"), {})
    pin.set_pin(PIN)
    with pytest.raises(ValueError, match="Wrong PIN"):
        server.order_submit_api({}, order(broker="Fake", pin="0000"), {})
    assert not fake.sent
    assert server.order_submit_api({}, order(broker="Fake", pin=PIN), {})["id"] == "ID1"


def test_preview_flags_a_live_ibkr_login():
    use(FakeBroker(live=True))
    p = server.order_preview_api({}, order(broker="Fake"), {})
    assert p["pin"]["required"] and p["mode"] == "LIVE"
    assert any("LIVE account" in w for w in p["warnings"])


def test_unknown_session_stops_the_order():
    fake = FakeBroker(live=ConnectionError("IB Gateway is not connected"))
    use(fake)
    with pytest.raises(ConnectionError):
        server.order_submit_api({}, order(broker="Fake"), {})
    assert not fake.sent


def test_named_broker_missing_never_falls_back():
    other = FakeBroker("Alpaca")
    use(other)
    with pytest.raises(RuntimeError, match="isn't connected"):
        server.order_submit_api({}, order(broker="Interactive Brokers"), {})
    with pytest.raises(RuntimeError, match="isn't connected"):
        server.order_preview_api({}, order(broker="Interactive Brokers"), {})
    assert not other.sent



# ---------- hard order-size limits ----------
class HoldingBroker(FakeBroker):
    def __init__(self, holdings, **kw):
        super().__init__(**kw)
        self.holdings = holdings

    def positions(self):
        return [{"symbol": s, "qty": q} for s, q in self.holdings.items()]


def test_no_limit_by_default():
    fake = FakeBroker()
    use(fake)
    assert config.MAX_ORDER_VALUE == 0 and config.MAX_ORDER_SHARES == 0
    assert server.order_submit_api({}, order(broker="Fake", qty=1000, price=500), {})["id"] == "ID1"


def test_order_over_the_value_limit_is_refused(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 5000.0)
    fake = FakeBroker()
    use(fake)
    with pytest.raises(ValueError, match=r"about \$10,000, over your limit of \$5,000"):
        server.order_submit_api({}, order(broker="Fake", qty=100, price=100), {})
    assert not fake.sent
    p = server.order_preview_api({}, order(broker="Fake", qty=100, price=100), {})
    assert "over your limit" in p["warnings"][0]
    assert server.order_submit_api({}, order(broker="Fake", qty=40, price=100), {})["id"] == "ID1"


def test_order_over_the_share_limit_is_refused(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_SHARES", 50.0)
    fake = FakeBroker()
    use(fake)
    with pytest.raises(ValueError, match="over your limit of 50 shares"):
        server.order_submit_api({}, order(broker="Fake", qty=51), {})
    assert not fake.sent


def test_option_contracts_count_100_shares_of_value(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 1000.0)
    fake = FakeBroker()
    use(fake)
    with pytest.raises(ValueError, match="over your limit"):
        server.order_submit_api({}, order(broker="Fake", symbol="AAPL260116C00200000", qty=1, price=12.5), {})
    assert not fake.sent


def test_selling_what_you_hold_is_never_stopped(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 1000.0)
    monkeypatch.setattr(config, "MAX_ORDER_SHARES", 10.0)
    fake = HoldingBroker({"AAPL": 500})
    use(fake)
    assert server.order_submit_api({}, order(broker="Fake", side="sell", qty=500, price=100), {})["id"] == "ID1"
    with pytest.raises(ValueError, match="over your limit"):   # more than held opens a short: limited
        server.order_submit_api({}, order(broker="Fake", side="sell", qty=501, price=100), {})
    short = HoldingBroker({"TSLA": -20}, name="Short")
    use(short)
    assert server.order_submit_api({}, order(broker="Short", symbol="TSLA", qty=20, price=300), {})["id"] == "ID1"


def test_a_value_limit_needs_a_price(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 1000.0)
    monkeypatch.setattr(server, "quotes", lambda syms: {})
    fake = FakeBroker()
    use(fake)
    with pytest.raises(ValueError, match="no price to check it against"):
        server.order_submit_api({}, order(broker="Fake", type="market", price=None, ref=None), {})
    with pytest.raises(ValueError, match="no price to check it against"):   # the page's own figure doesn't count
        server.order_submit_api({}, order(broker="Fake", type="market", price=None, ref=5), {})
    assert not fake.sent


def test_value_limit_uses_the_servers_quote_not_the_pages(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 5000.0)
    quote(monkeypatch, AAPL=200.0)
    fake = FakeBroker()
    use(fake)
    cheap = order(broker="Fake", type="market", price=None, qty=100, ref=0.01)   # the page says a cent a share
    with pytest.raises(ValueError, match=r"about \$20,000, over your limit of \$5,000"):
        server.order_submit_api({}, cheap, {})
    assert "over your limit" in server.order_preview_api({}, cheap, {})["warnings"][0]
    assert not fake.sent
    assert server.order_submit_api({}, {**cheap, "qty": 20}, {})["id"] == "ID1"   # $4,000 at the real price


def test_buy_limit_is_valued_at_its_own_price(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 5000.0)
    quote(monkeypatch, AAPL=200.0)
    fake = FakeBroker()
    use(fake)
    assert server.order_submit_api({}, order(broker="Fake", qty=40, price=100), {})["id"] == "ID1"   # can't cost more


def test_other_orders_are_valued_at_the_market_when_it_is_higher(monkeypatch):
    monkeypatch.setattr(config, "MAX_ORDER_VALUE", 5000.0)
    quote(monkeypatch, AAPL=200.0)
    fake = FakeBroker()
    use(fake)
    for kw in ({"side": "sell", "type": "limit", "price": 1},     # a short that fills at the market, not at $1
               {"side": "buy", "type": "stop", "price": 1},
               {"side": "sell", "type": "trailing", "price": 2}):
        with pytest.raises(ValueError, match=r"about \$8,000, over your limit"):
            server.order_submit_api({}, order(broker="Fake", qty=40, **kw), {})
    with pytest.raises(ValueError, match=r"about \$12,000, over your limit"):   # its own price, when that is higher
        server.order_submit_api({}, order(broker="Fake", qty=40, type="stop", price=300), {})
    assert not fake.sent


@pytest.mark.parametrize("bad", [{"side": "short"}, {"side": "SELL"}, {"side": None}, {"type": "moo"}, {"type": "MARKET"},
                                 {"tif": "ioc"}, {"qty": "nan"}, {"qty": "inf"}, {"qty": -1}, {"price": "nan"},
                                 {"price": -5}, {"take_profit": "inf"}, {"stop_loss": -1},
                                 {"type": "trailing", "price": "nan"}])
def test_orders_the_terminal_does_not_offer_are_refused(monkeypatch, bad):
    monkeypatch.setattr(config, "MAX_ORDER_SHARES", 50.0)   # a quantity that isn't a number must not slip past this
    fake = FakeBroker()
    use(fake)
    with pytest.raises(ValueError):
        server.order_submit_api({}, order(broker="Fake", **bad), {})
    with pytest.raises(ValueError):
        server.order_preview_api({}, order(broker="Fake", **bad), {})
    assert not fake.sent


def test_limit_options_ignore_junk(monkeypatch):
    for raw, want in (("", 0.0), ("0", 0.0), ("-5", 0.0), ("abc", 0.0), ("nan", 0.0), ("inf", 0.0), ("2500", 2500.0)):
        monkeypatch.setenv("MAX_ORDER_VALUE", raw)
        assert config._limit("MAX_ORDER_VALUE") == want, raw


def test_live_mode_always_needs_the_pin(monkeypatch):
    monkeypatch.setattr(config, "LIVE", True)
    fake = FakeBroker()
    use(fake)
    pin.set_pin(PIN)
    with pytest.raises(ValueError, match="Enter your trade PIN"):
        server.order_submit_api({}, order(broker="Fake"), {})
    assert not fake.sent


def test_ibkr_live_account_from_account_ids():
    from terminal.brokers.ibkr_broker import IBKRBroker

    class IB:
        def __init__(self, accounts):
            self.accounts = accounts

        def isConnected(self):
            return True

        def managedAccounts(self):
            return self.accounts

    b = IBKRBroker.__new__(IBKRBroker)
    b._run = lambda coro, timeout=20: asyncio.run(coro)
    for accounts, live in ((["DU1234567"], False), (["U1234567"], True), (["DU1", "U2"], True), ([], True)):
        b.ib = IB(accounts)
        assert b.live_account() is live, accounts


def test_failed_ibkr_connect_leaves_no_thread(monkeypatch):
    from terminal.brokers.ibkr_broker import IBKRBroker

    async def refuse(self):
        raise ConnectionRefusedError("nothing listening")

    monkeypatch.setattr(IBKRBroker, "_connect", refuse)
    before = threading.active_count()
    for _ in range(3):
        with pytest.raises(ConnectionRefusedError):
            IBKRBroker("127.0.0.1", 1, 99)
    time.sleep(0.3)
    assert threading.active_count() <= before


def test_retry_only_the_broker_that_failed(monkeypatch):
    asked = []
    monkeypatch.setattr(server, "connect_all", lambda only=None: asked.append(only) or ({}, {"Alpaca": "bad key"}))
    good = FakeBroker("Interactive Brokers")
    server._brokers.update(at=time.time() - 3600, brokers={good.name: good}, errors={"Alpaca": "bad key"})
    bs, errors = server.brokers()
    assert asked == [{"Alpaca"}] and bs["Interactive Brokers"] is good


def test_ai_tools_connect_once(monkeypatch):
    from terminal import brokers as brokers_pkg

    calls = []
    monkeypatch.setattr(brokers_pkg, "connect_all", lambda only=None: calls.append(only) or ({"Fake": FakeBroker()}, {}))
    tools._conn.update(at=0.0, brokers={}, errors={})
    tools.get_portfolio()
    tools.get_portfolio()
    assert calls == [None]


# ---------- keys never in error text; SEC links only ----------
def test_keys_scrubbed_from_errors(monkeypatch):
    monkeypatch.setattr(config, "FINNHUB_API_KEY", "fh_secret_value_123")
    msg = sources.clean_error(Exception("401 for url: https://finnhub.io/api/v1/x?symbol=A&token=fh_secret_value_123"))
    assert "fh_secret_value_123" not in msg
    assert "apikey=***" in sources.clean_error("https://x/stable/dcf?symbol=A&apikey=abc")
    assert "api_key=***" in sources.clean_error("https://x/fred?series_id=DFF&api_key=abc&file_type=json")


def test_failed_request_error_has_no_key(monkeypatch):
    import requests

    def boom(url, **kw):
        raise requests.HTTPError(f"500 Server Error for url: {url}?token=zzz_secret_zzz")

    monkeypatch.setattr(requests, "get", boom)
    with pytest.raises(RuntimeError) as e:
        sources._get("https://finnhub.io/api/v1/stock/earnings")
    assert "zzz_secret_zzz" not in str(e.value)


@pytest.mark.parametrize("url,ok", [
    ("https://www.sec.gov/Archives/edgar/data/1/x.htm", True), ("https://sec.gov/x", True),
    ("https://data.sec.gov/x.json", True), ("http://www.sec.gov/x", False),
    ("https://evil.example/?sec.gov", False), ("https://sec.gov.evil.example/x", False),
    ("https://evilsec.gov/x", False), ("https://user@www.sec.gov/x", False), ("http://127.0.0.1:8501/sec.gov", False),
])
def test_sec_links(url, ok):
    assert tools._sec_link(url) is ok


def test_sec_redirect_off_site_is_not_followed(monkeypatch):
    import requests

    calls = []

    class R:
        is_redirect = True
        headers = {"location": "http://169.254.169.254/latest"}

    monkeypatch.setattr(requests, "get", lambda url, **kw: calls.append(url) or R())
    out = tools.read_sec_filing("https://www.sec.gov/Archives/x.htm")
    assert "error" in out and calls == ["https://www.sec.gov/Archives/x.htm"]
    assert tools.read_sec_filing("https://example.com/?q=sec.gov")["error"] and len(calls) == 1


# ---------- money maths and stored data ----------
def test_fifo_with_fractional_shares_leaves_no_crumbs():
    t = lambda d: pd.Timestamp(f"2026-01-{d:02d} 15:00", tz="UTC")
    fills = pd.DataFrame([
        {"symbol": "A", "side": "buy", "qty": 0.1, "price": 10.0, "time": t(2)},
        {"symbol": "A", "side": "buy", "qty": 0.2, "price": 11.0, "time": t(3)},
        {"symbol": "A", "side": "sell", "qty": 0.3, "price": 12.0, "time": t(4)},
        {"symbol": "A", "side": "buy", "qty": 1.0, "price": 20.0, "time": t(5)},
        {"symbol": "A", "side": "sell", "qty": 1.0, "price": 19.0, "time": t(6)},
    ])
    closed = gains.realized(fills)
    assert len(closed) == 3, closed
    assert closed["pl"].round(9).tolist() == [0.2, 0.2, -1.0]


def test_fifo_short_then_cover():
    t = lambda d: pd.Timestamp(f"2026-02-{d:02d} 15:00", tz="UTC")
    fills = pd.DataFrame([{"symbol": "B", "side": "sell", "qty": 5, "price": 50.0, "time": t(2)},
                          {"symbol": "B", "side": "buy", "qty": 5, "price": 40.0, "time": t(3)}])
    c = gains.realized(fills)
    assert len(c) == 1 and c.iloc[0]["pl"] == 50.0 and c.iloc[0]["direction"] == "Short"


def test_folder_store_stays_inside_its_folder():
    f = store._Folder(str(DATA / "store"))
    f.put("prices/daily/AAPL.parquet", b"x")
    assert f.get("prices/daily/AAPL.parquet") == b"x"
    for key in ("prices/daily/../../../escape.parquet", "../outside.parquet"):
        with pytest.raises(ValueError):
            f.put(key, b"x")
        with pytest.raises(ValueError):
            f.get(key)
    assert not (DATA / "escape.parquet").exists()


def test_alert_remove_ignores_a_bad_index():
    alerts.add("AAPL", "above", 200)
    alerts.add("MSFT", "below", 300)
    server.alerts_api({}, {"action": "remove", "index": -1}, {})
    server.alerts_api({}, {"action": "remove", "index": 9}, {})
    assert [a["symbol"] for a in alerts.load()] == ["AAPL", "MSFT"]
    server.alerts_api({}, {"action": "remove", "index": 0}, {})
    assert [a["symbol"] for a in alerts.load()] == ["MSFT"]


# ---------- who may call (web/access.py) ----------
INGRESS, LAN, ADDON, KEY = "172.30.32.2", "192.168.1.50", "172.30.33.5", "correct-horse-battery-staple"


async def _inside(scope, receive, send):
    """Stands in for the app behind the guard: answers 200 'inside' to anything that reaches it."""
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": b"inside"})


def call(path="/", peer=LAN, method="GET", headers=None, query="", app=None):
    """One request straight into the ASGI app, as if from `peer`. (status, headers, body)"""
    sent = []
    scope = {"type": "http", "http_version": "1.1", "method": method, "scheme": "http", "path": path,
             "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
             "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
             "client": (peer, 50000) if peer else None, "server": ("testserver", 8501)}

    async def run():
        waiting = [{"type": "http.request", "body": b"", "more_body": False}]

        async def receive():
            if waiting:
                return waiting.pop()
            await asyncio.Event().wait()   # nothing more arrives; the app is watching for a disconnect

        async def send(message):
            sent.append(message)

        await (app or access.Guard(_inside))(scope, receive, send)

    asyncio.run(run())
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, body


def addon(monkeypatch, key=""):
    """As inside the add-on: listening on every address, with this access_key."""
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("ACCESS_KEY", key)


def test_home_assistant_gets_everything(monkeypatch):
    addon(monkeypatch)
    for path, method in (("/", "GET"), ("/api/account", "GET"), ("/api/orders/submit", "POST"), ("/static/app.js", "GET")):
        assert call(path, INGRESS, method)[::2] == (200, b"inside")


@pytest.mark.parametrize("peer", [LAN, ADDON, "172.30.32.1", "127.0.0.1", "::1", "10.0.0.2", "testclient", None])
def test_nobody_else_gets_in_without_a_key(monkeypatch, peer):
    addon(monkeypatch)
    for path, method in (("/", "GET"), ("/api/account", "GET"), ("/api/orders/submit", "POST"),
                         ("/api/orders/cancel", "POST"), ("/api/ask", "POST"), ("/static/app.js", "GET")):
        status, headers, body = call(path, peer, method, {"x-terminal": "1"})
        assert status == 401 and b"inside" not in body, (peer, path)
        assert headers["content-type"] == "application/json" and headers["cache-control"] == "no-store"


def test_a_browser_is_told_where_to_go(monkeypatch):
    addon(monkeypatch)
    status, headers, body = call("/", LAN, headers={"accept": "text/html,application/xhtml+xml"})
    assert status == 401 and headers["content-type"].startswith("text/html")
    assert b"Home Assistant sidebar" in body and b"inside" not in body


def test_a_forwarded_header_changes_nothing(monkeypatch):
    addon(monkeypatch, KEY)
    for h in ({"x-forwarded-for": INGRESS}, {"forwarded": f"for={INGRESS}"}, {"x-real-ip": INGRESS},
              {"x-ingress-path": "/api/hassio_ingress/abc"}, {"host": "172.30.32.2"}):
        assert call("/api/account", LAN, headers=h)[0] == 401


def test_the_access_key_lets_a_program_in(monkeypatch):
    addon(monkeypatch, KEY)
    assert call("/api/account", LAN, headers={"authorization": f"Bearer {KEY}"})[::2] == (200, b"inside")
    assert call("/api/account", ADDON, headers={"authorization": f"bearer {KEY}"})[0] == 200
    for wrong in ("Bearer nope", f"Bearer {KEY}x", f"Bearer {KEY[:-1]}", "Bearer ", f"Basic {KEY}", KEY, "Bearer caf\u00e9"):
        assert call("/api/account", LAN, headers={"authorization": wrong})[0] == 401, wrong


def test_a_browser_signs_in_once_with_the_key(monkeypatch):
    addon(monkeypatch, KEY)
    status, headers, body = call("/", LAN, query=f"key={KEY}")
    assert status == 303 and headers["location"] == "./" and body == b""
    cookie = headers["set-cookie"]
    assert KEY not in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Max-Age=2592000" in cookie
    session = cookie.split(";")[0]
    assert call("/", LAN, headers={"cookie": session})[::2] == (200, b"inside")
    assert call("/api/orders/submit", LAN, "POST", {"cookie": f"theme=dark; {session}"})[0] == 200
    # a wrong key, the key anywhere but the front page, and a made-up cookie all get nowhere
    assert call("/", LAN, query="key=nope")[0] == 401
    assert "set-cookie" not in call("/", LAN, query="key=nope")[1]
    assert call("/api/account", LAN, query=f"key={KEY}")[0] == 401
    assert call("/", LAN, "POST", query=f"key={KEY}")[0] == 401
    assert call("/", LAN, headers={"cookie": f"{access.COOKIE}={KEY}"})[0] == 401
    assert call("/", LAN, headers={"cookie": f"{access.COOKIE}="})[0] == 401
    # changing the key ends the session
    monkeypatch.setenv("ACCESS_KEY", KEY + "-changed")
    assert call("/", LAN, headers={"cookie": session})[0] == 401


@pytest.mark.parametrize("weak", ["", " ", "1234", "fifteen-chars-x"])
def test_no_key_or_a_short_key_means_home_assistant_only(monkeypatch, weak):
    addon(monkeypatch, weak)
    assert call("/api/account", LAN, headers={"authorization": f"Bearer {weak}"})[0] == 401
    assert call("/", LAN, query=f"key={weak}")[0] == 401
    assert call("/", LAN, headers={"cookie": f"{access.COOKIE}={access._cookie_value(weak)}"})[0] == 401
    assert call("/", INGRESS)[0] == 200


def test_on_your_own_pc_this_computer_needs_no_key(monkeypatch):
    for host in (None, "127.0.0.1", "localhost"):
        monkeypatch.delenv("HOST", raising=False) if host is None else monkeypatch.setenv("HOST", host)
        assert call("/api/account", "127.0.0.1")[0] == 200
        assert call("/api/account", "::1")[0] == 200
        assert call("/api/account", LAN)[0] == 401     # started some other way and reachable from outside
    monkeypatch.setenv("HOST", "not an address")
    assert call("/api/account", "127.0.0.1")[0] == 401


def test_the_real_app_is_behind_the_guard(monkeypatch):
    addon(monkeypatch)
    for path in ("/", "/api/pin", "/api/account", "/api/prefs", "/static/app.js", "/static/index.html", "/nope"):
        assert call(path, LAN, app=server.app)[0] == 401, path
    assert call("/api/orders/submit", ADDON, "POST", {"x-terminal": "1"}, app=server.app)[0] == 401
    assert call("/api/ask", ADDON, "POST", {"x-terminal": "1"}, app=server.app)[0] == 401
    status, _, body = call("/api/pin", INGRESS, app=server.app)
    assert status == 200 and b'"set":false' in body
    assert call("/static/app.js", INGRESS, app=server.app)[0] == 200


def test_a_websocket_from_outside_is_closed(monkeypatch):
    addon(monkeypatch)
    sent = []

    async def go(peer):
        async def receive():
            return {"type": "websocket.connect"}

        async def send(message):
            sent.append(message)
        await access.Guard(_inside)({"type": "websocket", "path": "/", "headers": [], "client": (peer, 1)}, receive, send)

    asyncio.run(go(LAN))
    assert sent == [{"type": "websocket.close", "code": 1008}]


# ---------- the classic screens' front door (web/gate.py) ----------
def test_classic_front_door_only_knows_home_assistant():
    assert gate.allowed(INGRESS)
    for peer in (LAN, ADDON, "172.30.32.1", "127.0.0.1", "", "172.30.32.20"):
        assert not gate.allowed(peer)


def test_classic_front_door_passes_allowed_callers_and_drops_the_rest():
    async def scenario():
        async def echo(reader, writer):
            while data := await reader.read(65536):
                writer.write(b"classic:" + data)
                await writer.drain()
            writer.close()

        inner = await asyncio.start_server(echo, "127.0.0.1", 0)
        inner_port = inner.sockets[0].getsockname()[1]

        async def through(allow, port=inner_port, payload=b"hello"):
            door = await gate.serve(0, port, allow=allow, host="127.0.0.1")
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", door.sockets[0].getsockname()[1])
                reply = asyncio.ensure_future(reader.read())   # read while sending, or a large echo backs up
                try:
                    writer.write(payload)
                    await writer.drain()
                    writer.write_eof()
                    return await asyncio.wait_for(reply, 10)
                except ConnectionError:
                    return b""   # hung up on without an answer
                finally:
                    writer.close()
            finally:
                door.close()

        async def browser():
            """Keeps its side open while it waits for the answer, as a browser does, then sends a second message."""
            door = await gate.serve(0, inner_port, allow=lambda peer: True, host="127.0.0.1")
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", door.sockets[0].getsockname()[1])
                got = []
                for message in (b"one", b"two"):
                    writer.write(message)
                    await writer.drain()
                    got.append(await asyncio.wait_for(reader.readexactly(len(b"classic:") + len(message)), 5))
                writer.close()
                return got
            finally:
                door.close()

        seen = []
        big = os.urandom(600_000)
        kept_open = await browser()
        results = (await through(lambda peer: seen.append(peer) or True),
                   await through(lambda peer: False),
                   await through(lambda peer: True, payload=big))
        inner.close()
        down = await through(lambda peer: True)   # the classic app isn't up (yet): closed, not hung
        return results, seen, big, down, kept_open

    (ok, refused, echoed), seen, big, down, kept_open = asyncio.run(scenario())
    assert kept_open == [b"classic:one", b"classic:two"]
    assert ok == b"classic:hello" and seen == ["127.0.0.1"]
    assert refused == b""
    assert echoed.replace(b"classic:", b"") == big
    assert down == b""

