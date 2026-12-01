"""Builds the brokers that are configured in .env."""
from __future__ import annotations

from .. import config
from .base import Broker, OrderRequest

__all__ = ["Broker", "OrderRequest", "connect_all"]


def connect_all(only: set[str] | None = None) -> tuple[dict[str, Broker], dict[str, str]]:
    """Returns (connected brokers by name, error message by name for ones that failed). `only` limits it to
    those names (a retry of the ones that failed, leaving working connections alone)."""
    brokers: dict[str, Broker] = {}
    errors: dict[str, str] = {}

    if (only is None or "Alpaca" in only) and config.ALPACA_API_KEY and config.ALPACA_SECRET_KEY:
        try:
            from .alpaca_broker import AlpacaBroker

            b = AlpacaBroker(config.ALPACA_API_KEY, config.ALPACA_SECRET_KEY, paper=not config.LIVE)
            b.account()
            brokers[b.name] = b
        except Exception as e:
            errors["Alpaca"] = str(e)

    if (only is None or "Interactive Brokers" in only) and config.IBKR_ENABLED:
        try:
            from .ibkr_broker import IBKRBroker

            b = IBKRBroker(config.IBKR_HOST, config.IBKR_PORT, config.IBKR_CLIENT_ID)
            brokers[b.name] = b
        except Exception as e:
            errors["Interactive Brokers"] = (
                f"{e or type(e).__name__} - is TWS / IB Gateway running on "
                f"{config.IBKR_HOST}:{config.IBKR_PORT} with API access enabled?"
            )

    return brokers, errors
