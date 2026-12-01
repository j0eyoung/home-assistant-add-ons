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
from web import server  # noqa: E402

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
    yield


def use(*brokers):
    server._brokers.update(at=time.time(), brokers={b.name: b for b in brokers}, errors={})


def order(**kw):
    return {"symbol": "AAPL", "side": "buy", "qty": 1, "type": "limit", "price": 100, "ref": 100, "confirm": True, **kw}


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
